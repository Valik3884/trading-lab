"""Щоденний цикл Trading Lab (09:00 Варшава).

  python -m lab.run_daily          повний запуск (ШІ — якщо є ANTHROPIC_API_KEY)
  python -m lab.run_daily --dry    без ШІ: перевірка даних і механіки (стан НЕ зберігається)

1. Свічки (крипта OKX, акції Yahoo) → сигнали бази v2 (та сама модель, що в бектесті).
2. Нові закриті свічки → ведення позицій: реальних і тіньових, для кожного з 6 рахунків
   (заявки акцій виконуються на відкритті наступної сесії).
3. Сигнали останньої свічки → ШІ (один виклик на сигнал, лише якщо хоч одна стратегія може його взяти).
4. Кожна стратегія: фільтри → вето за своїми сходинками → реальна угода або тіньова.
5. Журнал, статистика, позначка «сьогодні вже було».
"""
import datetime as dt
import sys
import traceback

from . import baseline, gate, journal, llm
from . import portfolio as pf
from .config import ASSETS, AI_TRIGGER_STRENGTH, HISTORY_DAYS, MODELS, NEWS_LIMIT, STRATEGIES
from .data import crypto, derivs, live, stocks

CATS = journal.CATS
UTC = dt.timezone.utc


def fetch():
    start = dt.date.today() - dt.timedelta(days=HISTORY_DAYS + 30)
    hist, src = {}, {}
    for a in ASSETS:
        if a["kind"] == "crypto":
            hist[a["key"]], src[a["key"]] = crypto.daily(a, start)
        else:
            hist[a["key"]], src[a["key"]] = stocks.yahoo_daily(a["yahoo"], rng="2y"), "yahoo"
    return hist, src


def r4(x):
    return None if x is None else float(f"{x:.4g}")


def package(sid, s, a, f, i, extra):
    closes = [r4(x) for x in f["c"][max(0, i - 29): i + 1]]
    ind = dict(close=r4(f["c"][i]), atr_pct=round(f["atr_pct"][i] * 100, 2), atr_pct_median90=round(f["atr_med"][i] * 100, 2),
               rsi2=round(f["rsi2"][i], 1), ema20=r4(f["ema20"][i]), ema50=r4(f["ema50"][i]), ema200=r4(f["ema200"][i]),
               sma200=r4(f["sma200"][i]), change_90d_pct=None if f["roc90"][i] is None else round(f["roc90"][i] * 100, 1),
               high_30d=r4(max(f["h"][max(0, i - 29): i + 1])), low_30d=r4(min(f["l"][max(0, i - 29): i + 1])))
    pkg = dict(id=sid, asset=a["key"], kind=a["kind"], signal_date=s["date"], direction=s["direction"],
               strength=s["strength"], model=s["model"], reasons=s["reasons"], indicators=ind, closes_30d=closes,
               stop_distance_pct=round(s["stop_dist"] / f["c"][i] * 100, 2), **extra)
    return pkg


def context(a):
    """Новини й деривативи для пакета. Збій одного джерела не зупиняє запуск."""
    out = {}
    try:
        out["news_48h"] = live.news(a["news"], limit=NEWS_LIMIT)
    except Exception as e:                          # noqa: BLE001
        out["news_48h"] = []; out["news_error"] = type(e).__name__
    if a["kind"] == "crypto":
        try:
            fr = derivs.okx_funding_recent(a["swap"])
            out["funding_daily_pct_7d"] = {d: round(v * 100, 4) for d, v in list(fr.items())[-7:]}
        except Exception as e:                      # noqa: BLE001
            out["funding_error"] = type(e).__name__
        try:
            out["open_interest_change_7d_pct"] = None if (x := live.okx_oi_change(a["key"])) is None else round(x * 100, 1)
        except Exception as e:                      # noqa: BLE001
            out["oi_error"] = type(e).__name__
    return out


def main(dry=False, today=None, hist=None, price=None, ai=None, funding=None, quiet=False):
    """Параметри після dry — лише для репетиції (tests/replay.py): підставлені дані, ціна входу і заглушка ШІ."""
    replay = hist is not None
    today = today or dt.datetime.now(UTC).date().isoformat()
    if hist is None:
        hist, src = fetch()
    else:
        src = {k: "replay" for k in hist}
    log = (lambda *a: None) if quiet else print
    feats, sigs, idx = {}, {}, {}
    for a in ASSETS:
        feats[a["key"]], sigs[a["key"]] = baseline.signals(hist[a["key"]], a["kind"], MODELS[a["kind"]])
        idx[a["key"]] = {d: i for i, d in enumerate(feats[a["key"]]["date"])}
    last_bar = {k: f["date"][-1] for k, f in feats.items()}
    last_close = {k: f["c"][-1] for k, f in feats.items()}
    log("Останні свічки:", last_bar, "джерела:", set(src.values()))

    state = journal.load_state()
    if state is None:
        state = journal.new_state(last_bar, last_close, today)
        log("Перший запуск: 6 рахунків по $100, історія до цього дня не відтворюється")
    if funding is None:
        funding = {}
    for a in ASSETS:
        if a["kind"] == "crypto" and a["key"] not in funding:
            try:
                funding[a["key"]] = derivs.okx_funding_recent(a["swap"])
            except Exception:                       # noqa: BLE001 — без funding день рахується як 0
                funding[a["key"]] = {}
    closed, events = [], []

    # ---- 2. нові закриті свічки → заявки, позиції, тіньові позиції
    for cat, kind in CATS.items():
        keys = [a["key"] for a in ASSETS if a["category"] == cat]
        new_dates = sorted({d for k in keys for d in idx[k] if d > state["last_bar"][k]})
        for d in new_dates:
            for s_name, st in STRATEGIES.items():
                A = state["accounts"][journal.acc_key(s_name, cat)]
                hold, model = st["max_hold_days"][kind], MODELS[kind]
                keep = []
                for item in sorted(A["pending"], key=lambda x: -x["sig"]["strength"]):
                    s = item["sig"]
                    i = idx[s["asset"]].get(d)
                    if i is None or d <= s["date"]:
                        keep.append(item); continue
                    why = pf.prefilter(st, kind, s, A["open"], A["cash"]) if item["book"] == "real" else None
                    p = None
                    if not why:
                        p, why = pf.size(st, kind, s, A["open"], A["cash"], feats[s["asset"]]["o"][i], d)
                    if why:
                        events.append(f"{s_name}/{cat} {s['asset']}: заявку скасовано — {why}"); continue
                    p.update(ai_risk=item.get("ai_risk"), ai_verdict=item.get("ai_verdict"), signal_id=item["signal_id"])
                    if item["book"] == "real":
                        A["cash"] -= p["fee_in"]; A["open"].append(p)
                    else:
                        A["shadow"].append(p)
                A["pending"] = keep
                for book in ("open", "shadow"):
                    for p in list(A[book]):
                        f = feats[p["asset"]]
                        i = idx[p["asset"]].get(d)
                        if i is None or d < p["entry_date"]:
                            continue
                        bar = dict(o=f["o"][i], h=f["h"][i], l=f["l"][i], c=f["c"][i])
                        ex, fc = pf.step(p, bar, dict(atr=f["atr"][i], sma5=f["sma5"][i], rsi2=f["rsi2"][i]),
                                         kind, model, hold, funding.get(p["asset"], {}).get(d, 0.0))
                        if book == "open":
                            A["cash"] += fc
                        if ex:
                            t, delta = pf.close(p, d, *ex, kind)
                            if book == "open":
                                A["cash"] += delta
                            A[book].remove(p)
                            closed.append(dict(t, account=journal.acc_key(s_name, cat), strategy=s_name, category=cat,
                                               book="real" if book == "open" else "shadow", signal_id=p.get("signal_id"),
                                               ai_risk=p.get("ai_risk"), ai_verdict=p.get("ai_verdict")))
        for k in keys:
            state["last_bar"][k] = max(state["last_bar"][k], last_bar[k])

    # ---- 3. сигнали останньої закритої свічки
    new = []
    for a in ASSETS:
        k, d = a["key"], last_bar[a["key"]]
        s = sigs[k].get(d)
        if s and d > state["last_signal"].get(k, ""):
            new.append(dict(s, asset=k, date=d, kind=a["kind"], category=a["category"], id=f"{d}-{k}"))
        state["last_signal"][k] = max(state["last_signal"].get(k, ""), d)
    new.sort(key=lambda s: -s["strength"])

    def can_take(s):
        cat, kind = s["category"], s["kind"]
        return [n for n, st in STRATEGIES.items()
                if not pf.prefilter(st, kind, s, state["accounts"][journal.acc_key(n, cat)]["open"]
                                    + [dict(asset=x["sig"]["asset"], dir=1, entry=0, stop=0, qty=0)
                                       for x in state["accounts"][journal.acc_key(n, cat)]["pending"]],
                                    state["accounts"][journal.acc_key(n, cat)]["cash"])]

    need_ai = [s for s in new if s["strength"] >= AI_TRIGGER_STRENGTH and can_take(s)]
    verdicts, status = {}, {}
    if need_ai:
        meta = {a["key"]: a for a in ASSETS}
        pkgs = [package(s["id"], s, meta[s["asset"]], feats[s["asset"]], idx[s["asset"]][s["date"]],
                        {} if replay else context(meta[s["asset"]])) for s in need_ai]
        if ai is not None:
            verdicts = ai(pkgs)
        elif dry:
            status = {p["id"]: "dry" for p in pkgs}
            print("DRY: пакет для ШІ (перший):\n", llm.prompt.user_message(pkgs[0])[:3000])
        else:
            try:
                verdicts, cost, cut = llm.review(pkgs)
                for p in pkgs[len(pkgs) - cut:]:
                    status[p["id"]] = "budget"
            except llm.NoKey:
                status = {p["id"]: "no_key" for p in pkgs}
            except llm.BudgetExhausted as e:
                print(e); status = {p["id"]: "budget" for p in pkgs}
            except Exception:                       # noqa: BLE001 — збій ШІ не зупиняє облік позицій
                traceback.print_exc(); status = {p["id"]: "error" for p in pkgs}
            journal.save_ai(today, [dict(package=p, verdict=verdicts.get(p["id"])) for p in pkgs])
        for p in pkgs:
            v = verdicts.get(p["id"])
            if v and "_error" in v:
                status[p["id"]] = "error:" + v["_error"]; verdicts.pop(p["id"])
            elif v:
                status[p["id"]] = "ok"

    # ---- 4. рішення кожної стратегії
    prices, sig_rows = {}, []
    for s in new:
        v = verdicts.get(s["id"])
        row = dict(id=s["id"], run_date=today, asset=s["asset"], category=s["category"], direction=s["direction"],
                   strength=s["strength"], reasons="; ".join(s["reasons"]),
                   ai_status=status.get(s["id"], "not_needed"), **({k: v.get(k) for k in
                   ("risk_level", "verdict", "confidence", "news_impact", "summary", "devils_advocate")} if v else {}))
        for n, st in STRATEGIES.items():
            A = state["accounts"][journal.acc_key(n, s["category"])]
            why = pf.prefilter(st, s["kind"], s, A["open"] + [dict(asset=x["sig"]["asset"], dir=1, entry=0, stop=0, qty=0)
                                                             for x in A["pending"]], A["cash"])
            if why:
                row[n] = f"пропуск: {why}"; continue
            vetoed = bool(v) and v["risk_level"] in st["veto_on"]
            book = "shadow" if vetoed else "real"
            tag = dict(ai_risk=v["risk_level"] if v else None, ai_verdict=v["verdict"] if v else None, signal_id=s["id"])
            if s["kind"] == "stock":
                A["pending"].append(dict(sig={k: s[k] for k in ("asset", "date", "direction", "strength", "stop_dist",
                                                                "atr_pct", "atr_med90")}, book=book, **tag))
                row[n] = "вето ШІ → тіньова заявка" if vetoed else "заявка на відкритті сесії"
                continue
            if s["asset"] not in prices:
                meta = next(a for a in ASSETS if a["key"] == s["asset"])
                prices[s["asset"]] = price(s["asset"]) if price else live.okx_price(meta["okx"])
            p, why = pf.size(st, "crypto", s, A["open"], A["cash"], prices[s["asset"]], today)
            if why:
                row[n] = f"пропуск: {why}"; continue
            p.update(tag)
            if book == "real":
                A["cash"] -= p["fee_in"]; A["open"].append(p); row[n] = f"відкрито за {prices[s['asset']]}"
            else:
                A["shadow"].append(p); row[n] = f"вето ШІ ({v['risk_level']}) → тіньова угода"
        sig_rows.append(row)

    # ---- 5. журнал і статистика
    eq_rows = []
    for n, c in journal.accounts():
        A = state["accounts"][journal.acc_key(n, c)]
        for p in A["open"] + A["shadow"]:                  # для дашборду: поточна ціна і незакритий результат
            p["last_price"] = last_close[p["asset"]]
            p["unrealized"] = round(pf.unrealized(p, last_close[p["asset"]]) + p["funding"] - p["fee_in"], 4)
        eq = A["cash"] + sum(pf.unrealized(p, last_close[p["asset"]]) for p in A["open"])
        eq_rows.append(dict(date=today, account=journal.acc_key(n, c), equity=round(eq, 4), cash=round(A["cash"], 4),
                            open=len(A["open"]), shadow_open=len(A["shadow"]), pending=len(A["pending"])))
    for cat, bm in state["bench"].items():                  # «купив і тримай» — для графіка
        eq_rows.append(dict(date=today, account=f"bench|{cat}", equity=round(bm["units"] * last_close[bm["asset"]], 4)))
    for e in events:
        log(" ", e)
    log(f"Закрито угод: {len(closed)} | нових сигналів: {len(new)} | на ШІ: {len(need_ai)}")
    for r in sig_rows:
        log(f"  {r['id']} {r['direction']} сила {r['strength']} ШІ={r['ai_status']} {r.get('risk_level') or ''} → "
              + " | ".join(f"{n}: {r[n]}" for n in STRATEGIES))
    if dry:
        log("DRY: стан не збережено")
        return
    journal.append_trades(closed)
    journal.append_signals(sig_rows)
    journal.append_equity(eq_rows)
    journal.save_state(state)
    day, month = llm.spent()
    journal.stats(state, last_close, dict(today=round(day, 4), month=round(month, 4),
                                           daily_cap=llm.DAILY_AI_CAP, monthly_cap=llm.MONTHLY_AI_CAP))
    if not replay:
        gate.mark_done()


if __name__ == "__main__":
    main(dry="--dry" in sys.argv)
