"""Бектест 3 стратегій на історії БЕЗ ШІ (ШІ знає минуле — його перевіряємо лише наперед).

  python -m lab.backtest tune    підбір параметрів моделей — дані ОБРІЗАНІ до кінця IN_SAMPLE (2026 не видно)
  python -m lab.backtest final   один запуск: IN_SAMPLE і «сліпий» OUT_OF_SAMPLE окремо, кожен рахунок з $100

Результат: data/backtest/ (report.md, summary.json, equity.json, trades.csv, tuning.json)

Припущення (на користь обережності):
- сигнал за закритою денною свічкою, вхід на ВІДКРИТТІ наступної; прослизання погіршує ціну, комісія з кожної сторони;
- стоп перевіряється за High/Low; відкриття вже за стопом (геп) → вихід за відкриттям;
- рухомий стоп крипти оновлюється на закритті і діє з наступної свічки;
- вихід акцій «на відскоку» — на відкритті після закриття вище SMA5;
- funding — реальний погодинний з Hyperliquid, сумований за добу (лонг платить при +, шорт отримує);
- ризик і ліміти — від поточного балансу; сума відкритих позицій ≤ 100% балансу (без плеча);
  угода, яку довелося урізати більш ніж на 75%, не відкривається;
- акції — ціни скориговані на спліти, без дивідендів (і в стратегій, і в «купив і тримай» однаково).
"""
import csv
import datetime as dt
import itertools
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from . import baseline
from . import portfolio as pf
from .config import (ASSETS, BENCHMARK, FEE, IN_SAMPLE, MIN_TRADES_FOR_VERDICT, MODELS,
                     OUT_OF_SAMPLE, SLIPPAGE, START_BALANCE, STRATEGIES)
from .data import crypto, derivs, stocks
from .data.http import cached

OUT = Path(__file__).resolve().parents[1] / "data" / "backtest"
YESTERDAY = (dt.date.today() - dt.timedelta(days=1)).isoformat()
IS = IN_SAMPLE
OOS = (OUT_OF_SAMPLE[0], OUT_OF_SAMPLE[1] or YESTERDAY)
FETCH_FROM = dt.date.fromisoformat(IS[0]) - dt.timedelta(days=330)
CATS = {"core": "crypto", "test": "stock"}

GRID = {   # невелика сітка — щоб не підганяти під шум
    "crypto": [dict(model="trend", breakout=b, trail_atr=k) for b, k in itertools.product((20, 55), (2.5, 3.5, 4.5))],
    "stock": [dict(model="pullback", rsi2_entry=10, exit_rule=e, stop_atr=k)
              for e, k in itertools.product(("sma5", "rsi2>65"), (2.0, 3.0, 4.0))],
}


# ---------------------------------------------------------------- дані
def load(until):
    end = dt.date.fromisoformat(YESTERDAY)
    hist, fund, src = {}, {}, {}
    for a in ASSETS:
        k = a["key"]
        if a["kind"] == "crypto":
            bars, s = cached(f"cr_{k}_{end}", lambda a=a: crypto.daily(a, FETCH_FROM, end))
            fr = cached(f"fund_{k}_{end}", lambda a=a: derivs.hl_funding_daily(a["hl"], FETCH_FROM + dt.timedelta(days=300), end))
            fund[k] = {d: v for d, v in fr.items() if d <= until}
            src[k] = s
        else:
            bars = cached(f"st_{k}_{end}", lambda a=a: stocks.yahoo_daily(a["yahoo"]))
            src[k] = "yahoo"
        hist[k] = [b for b in bars if FETCH_FROM.isoformat() <= b["date"] <= until]   # обрізка: майбутнього не видно
    return hist, fund, src


def features(hist, params):
    feats, sigs = {}, {}
    for a in ASSETS:
        feats[a["key"]], sigs[a["key"]] = baseline.signals(hist[a["key"]], a["kind"], params[a["kind"]])
    return feats, sigs


# ---------------------------------------------------------------- один рахунок
def run_account(st, cat, hist, feats, sigs, fund, start, end, params, tag):
    """Механіка позицій — з lab/portfolio.py (та сама, що й у живому запуску)."""
    kind = CATS[cat]
    model = params[kind]
    assets = [a["key"] for a in ASSETS if a["category"] == cat]
    idx = {k: {d: i for i, d in enumerate(feats[k]["date"])} for k in assets}
    dates = sorted({d for k in assets for d in idx[k] if start <= d <= end})
    hold = st["max_hold_days"][kind]

    cash, opened, trades, curve, pending = START_BALANCE, [], [], [], []
    skips, last_close = Counter(), {}

    def finish(p, d, px, why):
        nonlocal cash
        t, delta = pf.close(p, d, px, why, kind)
        cash += delta
        trades.append(dict(strategy=tag, category=cat, **t))
        opened.remove(p)

    for d in dates:
        # 1. входи за сигналами попереднього закриття — найсильніші першими
        for s in sorted(pending, key=lambda s: -s["strength"]):
            i = idx[s["asset"]].get(d)
            if i is None:
                continue
            why = pf.prefilter(st, kind, s, opened, cash)
            p = None
            if not why:
                p, why = pf.size(st, kind, s, opened, cash, feats[s["asset"]]["o"][i], d)
            if why:
                skips[why] += 1
                continue
            cash -= p["fee_in"]
            opened.append(p)
        pending = []

        # 2. ведення позицій
        for p in list(opened):
            f = feats[p["asset"]]
            i = idx[p["asset"]].get(d)
            if i is None:
                continue
            bar = dict(o=f["o"][i], h=f["h"][i], l=f["l"][i], c=f["c"][i])
            ind = dict(atr=f["atr"][i], sma5=f["sma5"][i], rsi2=f["rsi2"][i])
            ex, fund_cash = pf.step(p, bar, ind, kind, model, hold, fund.get(p["asset"], {}).get(d, 0.0))
            cash += fund_cash
            if ex:
                finish(p, d, *ex)

        # 3. рахунок за ринком на закритті
        for k in assets:
            if d in idx[k]:
                last_close[k] = feats[k]["c"][idx[k][d]]
        curve.append((d, cash + sum(pf.unrealized(p, last_close[p["asset"]]) for p in opened)))

        # 4. сигнали закриття → входи наступного торгового дня (крім останнього дня періоду)
        if d < end:
            for k in assets:
                s = sigs[k].get(d)
                if s:
                    pending.append({**s, "asset": k, "date": d})

    for p in list(opened):
        finish(p, dates[-1], last_close[p["asset"]], "кінець періоду")
    return trades, curve, skips


# ---------------------------------------------------------------- метрики
def max_dd(curve):
    peak, dd = curve[0][1], 0.0
    for _, v in curve:
        peak = max(peak, v)
        dd = min(dd, v / peak - 1)
    return dd


def metrics(trades, curve, skips):
    n = len(trades)
    win = [t for t in trades if t["pnl"] > 0]
    gw, gl = sum(t["pnl"] for t in win), -sum(t["pnl"] for t in trades if t["pnl"] <= 0)
    months = max(1, (dt.date.fromisoformat(curve[-1][0]) - dt.date.fromisoformat(curve[0][0])).days) / 30.44
    return dict(
        trades=n, trades_per_month=round(n / months, 2), win_rate=round(len(win) / n, 3) if n else None,
        profit_factor=round(gw / gl, 2) if gl else None, avg_r=round(sum(t["r"] for t in trades) / n, 3) if n else None,
        avg_days=round(sum(t["days"] for t in trades) / n, 1) if n else None,
        roi=round(curve[-1][1] / START_BALANCE - 1, 4), max_dd=round(max_dd(curve), 4), final=round(curve[-1][1], 2),
        fees=round(sum(t["fees"] for t in trades), 2), funding=round(sum(t["funding"] for t in trades), 2),
        capped=sum(t["capped"] for t in trades),
        long=sum(t["side"] == "LONG" for t in trades), short=sum(t["side"] == "SHORT" for t in trades),
        exits=dict(Counter(t["exit_reason"] for t in trades)), skips=dict(skips), enough=n >= MIN_TRADES_FOR_VERDICT)


def benchmark(hist, key, kind, start, end):
    bars = [b for b in hist[key] if start <= b["date"] <= end]
    units = START_BALANCE * (1 - FEE[kind]) / (bars[0]["o"] * (1 + SLIPPAGE[kind]))
    curve = [(b["date"], units * b["c"]) for b in bars]
    return curve, dict(asset=key, roi=round(curve[-1][1] / START_BALANCE - 1, 4), max_dd=round(max_dd(curve), 4),
                       final=round(curve[-1][1], 2))


def calibration(hist, feats, sigs, fund, start, end, params):
    """Кожен сигнал бази без портфельних лімітів і без фільтрів стратегій → результат у R за силою."""
    st = dict(directions={"crypto": ("LONG", "SHORT"), "stock": ("LONG",)}, risk_per_trade=0.01,
              max_category_risk=99, max_open=99, min_strength=0, extreme_vol_mult=99,
              max_hold_days=STRATEGIES["balanced"]["max_hold_days"], notional_cap=99)
    out = {}
    for cat in CATS:
        trades, _, _ = run_account(st, cat, hist, feats, sigs, fund, start, end, params, "calib")
        rows = defaultdict(list)
        for t in trades:
            rows[t["strength"]].append(t["r"])
        out[cat] = {s: dict(n=len(r), win=round(sum(x > 0 for x in r) / len(r), 3), avg_r=round(sum(r) / len(r), 3))
                    for s, r in sorted(rows.items())}
    return out


def marginal(all_trades):
    """Угоди активнішої стратегії, яких не було в спокійнішої (той самий актив і день сигналу). У R."""
    keys = {s: {(t["category"], t["asset"], t["signal_date"]) for t in all_trades if t["strategy"] == s} for s in STRATEGIES}
    out = {}
    for more, less in (("balanced", "conservative"), ("aggressive", "balanced")):
        for cat in CATS:
            extra = [t for t in all_trades if t["strategy"] == more and t["category"] == cat
                     and (cat, t["asset"], t["signal_date"]) not in keys[less]]
            out[f"{more}|{less}|{cat}"] = dict(
                n=len(extra), sum_r=round(sum(t["r"] for t in extra), 2),
                avg_r=round(sum(t["r"] for t in extra) / len(extra), 3) if extra else None,
                win_rate=round(sum(t["pnl"] > 0 for t in extra) / len(extra), 3) if extra else None)
    return out


def run_period(hist, feats, sigs, fund, start, end, params):
    accounts, curves, trades_all = {}, {}, []
    for s, st in STRATEGIES.items():
        accounts[s] = {}
        for cat in CATS:
            tr, curve, skips = run_account(st, cat, hist, feats, sigs, fund, start, end, params, s)
            trades_all += tr
            curves[f"{s}_{cat}"] = curve
            accounts[s][cat] = metrics(tr, curve, skips)
    bench = {}
    for cat, key in BENCHMARK.items():
        curves[f"bench_{cat}"], bench[cat] = benchmark(hist, key, CATS[cat], start, end)
    return dict(start=start, end=end, accounts=accounts, benchmark=bench, marginal=marginal(trades_all),
                calibration=calibration(hist, feats, sigs, fund, start, end, params)), curves, trades_all


# ---------------------------------------------------------------- підбір (лише IN_SAMPLE)
def tune():
    hist, fund, _ = load(until=IS[1])
    assert all(b["date"] <= IS[1] for v in hist.values() for b in v), "витік майбутнього"
    st = STRATEGIES["balanced"]                  # правило вибору задане наперед:
    result, best = {}, {}                        # макс. ROI / |просідання| у Збалансованої, якщо угод ≥ 30
    for kind, cat in (("crypto", "core"), ("stock", "test")):
        rows = []
        for p in GRID[kind]:
            params = {**MODELS, kind: p}
            feats, sigs = features(hist, params)
            tr, curve, skips = run_account(st, cat, hist, feats, sigs, fund, IS[0], IS[1], params, "balanced")
            m = metrics(tr, curve, skips)
            score = m["roi"] / max(abs(m["max_dd"]), 0.05) if m["trades"] >= MIN_TRADES_FOR_VERDICT else float("-inf")
            rows.append(dict(params=p, trades=m["trades"], roi=m["roi"], max_dd=m["max_dd"],
                             pf=m["profit_factor"], score=round(score, 3)))
            print(f"  {cat} {p} → угод {m['trades']:3}  ROI {m['roi']*100:+6.1f}%  DD {m['max_dd']*100:6.1f}%  "
                  f"PF {m['profit_factor']}  бал {score:.2f}")
        result[kind] = rows
        best[kind] = max(rows, key=lambda r: r["score"])["params"]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "tuning.json").write_text(json.dumps(dict(period=IS, rule="max ROI/|maxDD| (Balanced, ≥30 угод)",
                                                     grid=result, chosen=best), ensure_ascii=False, indent=1),
                                     encoding="utf-8")
    print("ОБРАНО:", best)
    return best


# ---------------------------------------------------------------- фінальний запуск
def pct(x):
    return "—" if x is None else f"{x * 100:+.1f}%"


def report(summary):
    L = [f"# Бектест 3 стратегій без ШІ — baseline {summary['baseline']}", "",
         f"Кожен рахунок стартує з ${START_BALANCE:.0f} окремо в кожному періоді. Параметри моделей підібрано лише на "
         f"{IS[0]} … {IS[1]}; {OOS[0]} … {OOS[1]} — «сліпий» тест, запущений один раз.", "",
         f"Моделі: крипта — {summary['models']['crypto']}; акції — {summary['models']['stock']}.", ""]
    for cat, title in (("core", "Core — крипта"), ("test", "Test — акції США (лише LONG)")):
        L += [f"## {title}", "",
              "| | 2024–2025: прибуток | просідання | угод | 2026 (сліпий): прибуток | просідання | угод |",
              "|---|---|---|---|---|---|---|"]
        a, b = summary["is"], summary["oos"]
        for s, cfg in STRATEGIES.items():
            x, y = a["accounts"][s][cat], b["accounts"][s][cat]
            L.append(f"| {cfg['label']} | {pct(x['roi'])} | {pct(x['max_dd'])} | {x['trades']}{'' if x['enough'] else ' ⚠'} | "
                     f"{pct(y['roi'])} | {pct(y['max_dd'])} | {y['trades']}{'' if y['enough'] else ' ⚠'} |")
        x, y = a["benchmark"][cat], b["benchmark"][cat]
        L += [f"| **Купив і тримай {x['asset']}** | {pct(x['roi'])} | {pct(x['max_dd'])} | — | {pct(y['roi'])} | "
              f"{pct(y['max_dd'])} | — |", "", "⚠ — менше 30 угод: висновок статистично ненадійний.", "",
              "| Деталі | Період | Виграшні | Profit Factor | Сер. R | Сер. днів | Комісії $ | Funding $ | LONG/SHORT |",
              "|---|---|---|---|---|---|---|---|---|"]
        for s, cfg in STRATEGIES.items():
            for per, P in (("2024–25", a), ("2026", b)):
                m = P["accounts"][s][cat]
                L.append(f"| {cfg['label']} | {per} | {'—' if m['win_rate'] is None else f'{m['win_rate']*100:.0f}%'} | "
                         f"{m['profit_factor'] or '—'} | {m['avg_r'] if m['avg_r'] is not None else '—'} | "
                         f"{m['avg_days'] or '—'} | {m['fees']} | {m['funding']} | {m['long']}/{m['short']} |")
        L.append("")
    L += ["## Додаткові угоди (що дає активність), у R", "",
          "| Порівняння | Категорія | 2024–25: угод | сума R | 2026: угод | сума R |", "|---|---|---|---|---|---|"]
    for k, v in summary["is"]["marginal"].items():
        more, less, cat = k.split("|")
        w = summary["oos"]["marginal"][k]
        L.append(f"| {STRATEGIES[more]['label']} понад {STRATEGIES[less]['label']} | {cat} | {v['n']} | {v['sum_r']} | {w['n']} | {w['sum_r']} |")
    L += ["", "## Сила сигналу → результат (усі сигнали бази, без фільтрів стратегій)", ""]
    for cat in CATS:
        L += [f"**{cat}**", "", "| Сила | 2024–25: сигналів | виграшні | сер. R | 2026: сигналів | виграшні | сер. R |",
              "|---|---|---|---|---|---|---|"]
        ci, co = summary["is"]["calibration"][cat], summary["oos"]["calibration"][cat]
        for s in sorted({*map(int, ci), *map(int, co)}):
            f = lambda x: f"{x['n']} | {x['win']*100:.0f}% | {x['avg_r']:+.2f}" if x else "— | — | —"
            L.append(f"| {s} | {f(ci.get(s) or ci.get(str(s)))} | {f(co.get(s) or co.get(str(s)))} |")
        L.append("")
    return "\n".join(L)


def final():
    hist, fund, src = load(until=OOS[1])
    feats, sigs = features(hist, MODELS)
    a, ca, ta = run_period(hist, feats, sigs, fund, IS[0], IS[1], MODELS)
    b, cb, tb = run_period(hist, feats, sigs, fund, OOS[0], OOS[1], MODELS)
    summary = dict(generated=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), baseline=baseline.VERSION,
                   models=MODELS, sources=src, is_=None, **{"is": a, "oos": b})
    summary.pop("is_")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    eq = {}
    for per, curves in (("is", ca), ("oos", cb)):
        for k, curve in curves.items():
            eq[f"{per}_{k}"] = {d: round(v, 2) for i, (d, v) in enumerate(curve) if i % 5 == 0 or i == len(curve) - 1}
    (OUT / "equity.json").write_text(json.dumps(eq), encoding="utf-8")
    rows = [{**t, "period": "is"} for t in ta] + [{**t, "period": "oos"} for t in tb]
    with open(OUT / "trades.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    text = report(summary)
    (OUT / "report.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    {"tune": tune, "final": final}[sys.argv[1] if len(sys.argv) > 1 else "final"]()
