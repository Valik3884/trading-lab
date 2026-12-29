"""Бектест 3 стратегій на історії БЕЗ ШІ (ШІ знає минуле — його перевіряємо лише наперед).

Запуск:  python -m lab.backtest
Результат: data/backtest/report.md, summary.json, equity.json, trades.csv

Припущення (чесно, на користь обережності):
- сигнал за закритою денною свічкою, вхід на ВІДКРИТТІ наступної (крипта: 00:00 UTC ≈ час запуску; акції: наступна сесія);
- прослизання погіршує ціну входу й виходу, комісія — з кожної сторони;
- свічка зачепила і стоп, і ціль → стоп; відкриття вже за стопом (геп) → вихід за відкриттям;
- funding — реальний погодинний з Hyperliquid, сумований за добу (лонг платить при +, шорт отримує);
- без плеча: сума відкритих позицій рахунку ≤ 100% поточного балансу; угода, яку довелося урізати більш ніж
  на 75%, не відкривається;
- акції — ціни скориговані на спліти, без дивідендів (і в стратегій, і в «купив і тримай» однаково).
"""
import csv
import datetime as dt
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import baseline
from .config import (ASSETS, BACKTEST_YEARS, BENCHMARK, FEE, MAX_TOTAL_NOTIONAL, MIN_TRADES_FOR_VERDICT,
                     SLIPPAGE, START_BALANCE, STRATEGIES)
from .data import crypto, derivs, stocks
from .data.http import cached

OUT = Path(__file__).resolve().parents[1] / "data" / "backtest"
END = dt.date.today() - dt.timedelta(days=1)
START = END - dt.timedelta(days=round(365.25 * BACKTEST_YEARS))
OOS_START = END - dt.timedelta(days=365)            # останні 12 місяців — перевірка калібрування
FETCH_FROM = START - dt.timedelta(days=320)         # розгін EMA200
MIN_FILL = 0.25                                      # урізали більш ніж на 75% → пропуск


# ---------------------------------------------------------------- дані
def load():
    hist, fund, src = {}, {}, {}
    for a in ASSETS:
        k = a["key"]
        if a["kind"] == "crypto":
            bars, s = cached(f"cr_{k}_{END}", lambda a=a: crypto.daily(a, FETCH_FROM, END))
            fund[k] = cached(f"fund_{k}_{END}", lambda a=a: derivs.hl_funding_daily(a["hl"], START - dt.timedelta(days=5), END))
            src[k] = s
        else:
            bars = cached(f"st_{k}_{END}", lambda a=a: stocks.yahoo_daily(a["yahoo"]))
            src[k] = "yahoo"
        hist[k] = [b for b in bars if FETCH_FROM.isoformat() <= b["date"] <= END.isoformat()]
        print(f"  {k:5} {len(hist[k]):5} свічок  {hist[k][0]['date']} … {hist[k][-1]['date']}  ({src[k]})")
    return hist, fund, src


# ---------------------------------------------------------------- один рахунок
def run_account(name, cat, hist, sigs, fund):
    st = STRATEGIES[name]
    assets = [a for a in ASSETS if a["category"] == cat]
    kind = assets[0]["kind"]
    fee, slip = FEE[kind], SLIPPAGE[kind]
    by_date = {a["key"]: {b["date"]: b for b in hist[a["key"]]} for a in assets}
    dates = sorted({d for a in assets for d in by_date[a["key"]] if START.isoformat() <= d <= END.isoformat()})
    risk_usd = START_BALANCE * st["risk_per_trade"]
    cap_risk = START_BALANCE * st["max_category_risk"]

    cash, opened, trades, curve, pending = START_BALANCE, [], [], [], []
    skips = Counter()
    last_close = {}

    def close(p, d, px, why):
        nonlocal cash
        px *= 1 - p["dir"] * slip
        gross = p["dir"] * p["qty"] * (px - p["entry"])
        fee_out = p["qty"] * px * fee
        cash += gross - fee_out
        pnl = gross - p["fee_in"] - fee_out + p["funding"]
        trades.append(dict(strategy=name, category=cat, asset=p["asset"], side="LONG" if p["dir"] > 0 else "SHORT",
                           strength=p["strength"], signal_date=p["signal_date"], entry_date=p["entry_date"],
                           exit_date=d, days=p["bars"], entry=round(p["entry"], 6), exit=round(px, 6),
                           notional=round(p["notional"], 2), risk=round(p["risk"], 3), capped=p["capped"],
                           fees=round(p["fee_in"] + fee_out, 4), funding=round(p["funding"], 4),
                           pnl=round(pnl, 4), r=round(pnl / p["risk"], 3), exit_reason=why))
        opened.remove(p)

    for d in dates:
        # 1. входи за сигналами вчорашнього закриття — найсильніші першими
        for s in sorted(pending, key=lambda s: -s["strength"]):
            bar = by_date[s["asset"]].get(d)
            if not bar:
                continue
            side = s["direction"]
            if side not in st["directions"][kind]:
                skips["напрямок заборонений"] += 1; continue
            if s["strength"] < st["min_strength"]:
                skips["слабкий сигнал"] += 1; continue
            if s["atr_pct"] > st["extreme_vol_mult"] * s["atr_med90"]:
                skips["екстремальна волатильність"] += 1; continue
            if any(p["asset"] == s["asset"] for p in opened):
                skips["актив уже в позиції"] += 1; continue
            if len(opened) >= st["max_open"]:
                skips["ліміт позицій"] += 1; continue
            if sum(p["risk"] for p in opened) + risk_usd > cap_risk + 1e-9:
                skips["ліміт ризику категорії"] += 1; continue
            dr = 1 if side == "LONG" else -1
            entry = bar["o"] * (1 + dr * slip)
            want = risk_usd / (s["stop_dist"] / entry)
            room = cash * MAX_TOTAL_NOTIONAL - sum(p["notional"] for p in opened)
            notional = min(want, room)
            if notional < MIN_FILL * want:
                skips["немає місця (без плеча)"] += 1; continue
            qty = notional / entry
            p = dict(asset=s["asset"], dir=dr, strength=s["strength"], signal_date=s["date"], entry_date=d,
                     entry=entry, qty=qty, notional=notional, risk=qty * s["stop_dist"],
                     stop=entry - dr * s["stop_dist"], target=entry + dr * st["rr"] * s["stop_dist"],
                     fee_in=notional * fee, funding=0.0, bars=0, capped=notional < want - 1e-9)
            cash -= p["fee_in"]
            opened.append(p)
        pending = []

        # 2. ведення позицій
        for p in list(opened):
            bar = by_date[p["asset"]].get(d)
            if not bar:
                continue
            o, h, l, c = bar["o"], bar["h"], bar["l"], bar["c"]
            ex = None
            if p["bars"] > 0:                                   # геп на відкритті (не в день входу)
                if p["dir"] * (o - p["stop"]) <= 0:
                    ex = (o, "геп через стоп")
                elif p["dir"] * (o - p["target"]) >= 0:
                    ex = (o, "геп через ціль")
            if not ex:
                hit_stop = l <= p["stop"] if p["dir"] > 0 else h >= p["stop"]
                hit_tgt = h >= p["target"] if p["dir"] > 0 else l <= p["target"]
                if hit_stop:
                    ex = (p["stop"], "стоп")                     # стоп і ціль в одній свічці → стоп
                elif hit_tgt:
                    ex = (p["target"], "ціль")
            if kind == "crypto":
                f = -p["dir"] * fund[p["asset"]].get(d, 0.0) * p["qty"] * c
                p["funding"] += f
                cash += f
            p["bars"] += 1
            if not ex and p["bars"] >= st["max_hold_days"]:
                ex = (c, "час")
            if ex:
                close(p, d, *ex)

        # 3. рахунок за ринком на закритті
        for a in assets:
            if d in by_date[a["key"]]:
                last_close[a["key"]] = by_date[a["key"]][d]["c"]
        curve.append((d, cash + sum(p["dir"] * p["qty"] * (last_close[p["asset"]] - p["entry"]) for p in opened)))

        # 4. сигнали закриття → входи наступного торгового дня
        for a in assets:
            s = sigs[a["key"]].get(d)
            if s:
                pending.append({**s, "asset": a["key"], "date": d})

    for p in list(opened):
        close(p, dates[-1], last_close[p["asset"]], "кінець тесту")
    return trades, curve, skips


# ---------------------------------------------------------------- метрики
def max_dd(curve):
    peak, dd = curve[0][1], 0.0
    for _, v in curve:
        peak = max(peak, v)
        dd = min(dd, v / peak - 1)
    return dd


def roi_between(curve, a, b):
    seg = [v for d, v in curve if a <= d <= b]
    return seg[-1] / seg[0] - 1 if len(seg) > 1 else 0.0


def metrics(trades, curve, skips):
    n = len(trades)
    win = [t for t in trades if t["pnl"] > 0]
    gw, gl = sum(t["pnl"] for t in win), -sum(t["pnl"] for t in trades if t["pnl"] <= 0)
    months = (dt.date.fromisoformat(curve[-1][0]) - dt.date.fromisoformat(curve[0][0])).days / 30.44
    oos = OOS_START.isoformat()
    return dict(
        trades=n, trades_per_month=round(n / months, 2), win_rate=round(len(win) / n, 3) if n else None,
        profit_factor=round(gw / gl, 2) if gl else None, avg_r=round(sum(t["r"] for t in trades) / n, 3) if n else None,
        roi=round(curve[-1][1] / START_BALANCE - 1, 4), max_dd=round(max_dd(curve), 4),
        roi_is=round(roi_between(curve, curve[0][0], oos), 4), roi_oos=round(roi_between(curve, oos, curve[-1][0]), 4),
        trades_oos=sum(t["entry_date"] >= oos for t in trades),
        final=round(curve[-1][1], 2), fees=round(sum(t["fees"] for t in trades), 2),
        funding=round(sum(t["funding"] for t in trades), 2), capped=sum(t["capped"] for t in trades),
        long=sum(t["side"] == "LONG" for t in trades), short=sum(t["side"] == "SHORT" for t in trades),
        exits=dict(Counter(t["exit_reason"] for t in trades)), skips=dict(skips),
        enough=n >= MIN_TRADES_FOR_VERDICT,
    )


def benchmark(hist, key, kind):
    bars = [b for b in hist[key] if START.isoformat() <= b["date"] <= END.isoformat()]
    entry = bars[0]["o"] * (1 + SLIPPAGE[kind])
    units = START_BALANCE * (1 - FEE[kind]) / entry
    curve = [(b["date"], units * b["c"]) for b in bars]
    oos = OOS_START.isoformat()
    return curve, dict(asset=key, roi=round(curve[-1][1] / START_BALANCE - 1, 4), max_dd=round(max_dd(curve), 4),
                       roi_is=round(roi_between(curve, curve[0][0], oos), 4),
                       roi_oos=round(roi_between(curve, oos, curve[-1][0]), 4), final=round(curve[-1][1], 2))


# ---------------------------------------------------------------- калібрування сили (правка 5)
def calibrate(hist, sigs, fund):
    """Кожен сигнал окремо, без портфельних лімітів: стоп 1.5 ATR, ціль 2R, ≤10 днів. Результат у R після витрат."""
    rows = []
    for a in ASSETS:
        k, kind = a["key"], a["kind"]
        bars = hist[k]
        idx = {b["date"]: i for i, b in enumerate(bars)}
        cost = FEE[kind] + SLIPPAGE[kind]
        for d, s in sigs[k].items():
            if d < START.isoformat() or (kind == "stock" and s["direction"] != "LONG"):
                continue
            i = idx[d] + 1
            if i >= len(bars):
                continue
            dr = 1 if s["direction"] == "LONG" else -1
            entry, sd = bars[i]["o"], s["stop_dist"]
            stop, tgt = entry - dr * sd, entry + dr * 2 * sd
            r, fr = None, 0.0
            for j in range(i, min(i + 10, len(bars))):
                b = bars[j]
                if kind == "crypto":
                    fr += -dr * fund[k].get(b["date"], 0.0)
                if j > i and dr * (b["o"] - stop) <= 0:
                    r = dr * (b["o"] - entry) / sd; break
                if j > i and dr * (b["o"] - tgt) >= 0:
                    r = dr * (b["o"] - entry) / sd; break
                if (b["l"] <= stop) if dr > 0 else (b["h"] >= stop):
                    r = -1.0; break
                if (b["h"] >= tgt) if dr > 0 else (b["l"] <= tgt):
                    r = 2.0; break
            else:
                if j < i + 9:                   # історія скінчилась раніше 10 днів — не рахуємо
                    continue
                r = dr * (bars[j]["c"] - entry) / sd
            if r is None:
                continue
            r += (fr - 2 * cost) * entry / sd   # витрати й funding у частках ризику
            rows.append(dict(asset=k, cat=a["category"], strength=s["strength"], side=s["direction"],
                             oos=d >= OOS_START.isoformat(), r=r))
    table = {}
    for cat in ("core", "test"):
        for per, sel in (("is", False), ("oos", True)):
            for strength in range(0, 11):
                rs = [x["r"] for x in rows if x["cat"] == cat and x["oos"] == sel and x["strength"] == strength]
                if rs:
                    table.setdefault(cat, {}).setdefault(per, {})[strength] = dict(
                        n=len(rs), win=round(sum(r > 0 for r in rs) / len(rs), 3), avg_r=round(sum(rs) / len(rs), 3))
    return table


def marginal(all_trades):
    """Угоди активнішої стратегії, яких не було в спокійнішої (той самий актив і день сигналу). У R — чесно при різному ризику."""
    keys = {s: {(t["category"], t["asset"], t["signal_date"]) for t in all_trades if t["strategy"] == s} for s in STRATEGIES}
    out = {}
    for more, less in (("balanced", "conservative"), ("aggressive", "balanced")):
        for cat in ("core", "test"):
            extra = [t for t in all_trades if t["strategy"] == more and t["category"] == cat
                     and (cat, t["asset"], t["signal_date"]) not in keys[less]]
            out[f"{more}_vs_{less}_{cat}"] = dict(
                n=len(extra), sum_r=round(sum(t["r"] for t in extra), 2),
                avg_r=round(sum(t["r"] for t in extra) / len(extra), 3) if extra else None,
                win_rate=round(sum(t["pnl"] > 0 for t in extra) / len(extra), 3) if extra else None)
    return out


# ---------------------------------------------------------------- звіт
def pct(x):
    return "—" if x is None else f"{x * 100:+.1f}%"


def wr(x):
    return "—" if x is None else f"{x * 100:.0f}%"


def report(summary):
    L = [f"# Бектест 3 стратегій без ШІ — {summary['period']['start']} … {summary['period']['end']}",
         "", f"Старт ${START_BALANCE:.0f} на кожен рахунок. Останні 12 місяців (з {summary['period']['oos_start']}) — "
         "окрема перевірка поза калібруванням.", ""]
    for cat, title in (("core", "Core — крипта"), ("test", "Test — акції США (лише LONG)")):
        b = summary["benchmark"][cat]
        L += [f"## {title}", "",
              "| | Угод | На міс. | Виграшні | Profit Factor | Сер. R | ROI | Макс. просідання | ROI до OOS | ROI OOS | Урізано (без плеча) |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for s, cfg in STRATEGIES.items():
            m = summary["accounts"][s][cat]
            flag = "" if m["enough"] else " ⚠"
            L.append(f"| {cfg['label']}{flag} | {m['trades']} | {m['trades_per_month']} | "
                     f"{wr(m['win_rate'])} | "
                     f"{m['profit_factor'] or '—'} | {m['avg_r'] if m['avg_r'] is not None else '—'} | {pct(m['roi'])} | "
                     f"{pct(m['max_dd'])} | {pct(m['roi_is'])} | {pct(m['roi_oos'])} | {m['capped']} |")
        L.append(f"| **Купив і тримай {b['asset']}** | 1 | — | — | — | — | {pct(b['roi'])} | {pct(b['max_dd'])} | "
                 f"{pct(b['roi_is'])} | {pct(b['roi_oos'])} | — |")
        L += ["", "⚠ — менше 30 угод: висновок статистично ненадійний.", ""]
    L += ["## Додаткові угоди (що дає активність)", "",
          "| Порівняння | Категорія | Додаткових угод | Сума R | Сер. R | Виграшні |", "|---|---|---|---|---|---|"]
    for k, v in summary["marginal"].items():
        more, _, less, cat = k.split("_")
        L.append(f"| {STRATEGIES[more]['label']} понад {STRATEGIES[less]['label']} | {cat} | {v['n']} | {v['sum_r']} | "
                 f"{v['avg_r'] if v['avg_r'] is not None else '—'} | {wr(v['win_rate'])} |")
    L += ["", "## Калібрування сили сигналу (кожен сигнал окремо: стоп 1.5 ATR, ціль 2R, ≤10 днів, після витрат)", "",
          "Сусідні дні одного активу часто дають той самий сигнал, тому сигнали не незалежні.", ""]
    for cat in ("core", "test"):
        L += [f"**{cat}**", "", "| Сила | Сигналів до OOS | Виграшні | Сер. R | Сигналів OOS | Виграшні | Сер. R |",
              "|---|---|---|---|---|---|---|"]
        t = summary["calibration"].get(cat, {})
        for s in range(11):
            a, b = t.get("is", {}).get(s), t.get("oos", {}).get(s)
            if a or b:
                f = lambda x: (f"{x['n']} | {x['win']*100:.0f}% | {x['avg_r']:+.2f}" if x else "— | — | —")
                L.append(f"| {s} | {f(a)} | {f(b)} |")
        L.append("")
    return "\n".join(L)


def main():
    print(f"Період {START} … {END}; завантаження історії…")
    hist, fund, src = load()
    sigs = {k: baseline.signals(bars) for k, bars in hist.items()}
    all_trades, curves, accounts = [], {}, {}
    for s in STRATEGIES:
        accounts[s] = {}
        for cat in ("core", "test"):
            trades, curve, skips = run_account(s, cat, hist, sigs, fund)
            all_trades += trades
            curves[f"{s}_{cat}"] = curve
            accounts[s][cat] = metrics(trades, curve, skips)
    bench = {}
    for cat, key in BENCHMARK.items():
        kind = next(a["kind"] for a in ASSETS if a["key"] == key)
        curves[f"bench_{cat}"], bench[cat] = benchmark(hist, key, kind)

    summary = dict(generated=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                   period=dict(start=START.isoformat(), end=END.isoformat(), oos_start=OOS_START.isoformat()),
                   sources=src, accounts=accounts, benchmark=bench,
                   marginal=marginal(all_trades), calibration=calibrate(hist, sigs, fund))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    weekly = defaultdict(dict)                         # крива по тижнях — для графіка на дашборді
    for k, curve in curves.items():
        for i, (d, v) in enumerate(curve):
            if i % 7 == 0 or i == len(curve) - 1 or k.endswith("test") and i % 5 == 0:
                weekly[k][d] = round(v, 2)
    (OUT / "equity.json").write_text(json.dumps(weekly, ensure_ascii=False), encoding="utf-8")
    with open(OUT / "trades.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(all_trades[0]))
        w.writeheader()
        w.writerows(all_trades)
    (OUT / "report.md").write_text(report(summary), encoding="utf-8")
    print(report(summary))


if __name__ == "__main__":
    main()
