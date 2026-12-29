"""Журнал і стан: усе зберігається в data/ і комітиться ботом після кожного запуску.

data/state.json     рахунки (cash, відкриті, тіньові, заявки), останні оброблені свічки, старт еталонів
data/trades.csv     закриті угоди — реальні (book=real) і тіньові (book=shadow, ШІ наклав вето)
data/signals.csv    кожен сигнал бази: вердикт ШІ і рішення кожної з 3 стратегій
data/equity.csv     баланс кожного рахунку за ринком після кожного запуску
data/ai/<дата>.json повні пакети й відповіді ШІ — для перевірки
data/stats.json     зведення для дашборду
"""
import csv
import datetime as dt
import json
from pathlib import Path

from .config import BENCHMARK, FEE, MIN_TRADES_FOR_VERDICT, START_BALANCE, STRATEGIES

DATA = Path(__file__).resolve().parents[1] / "data"
STATE = DATA / "state.json"
TRADE_FIELDS = ["account", "strategy", "category", "book", "signal_id", "ai_risk", "ai_verdict", "asset", "side",
                "strength", "signal_date", "entry_date", "exit_date", "days", "entry", "exit", "notional", "risk",
                "capped", "fees", "funding", "pnl", "r", "exit_reason"]
SIGNAL_FIELDS = ["id", "run_date", "asset", "category", "direction", "strength", "reasons", "ai_status", "risk_level",
                 "verdict", "confidence", "news_impact", "summary", "devils_advocate", *STRATEGIES]
EQUITY_FIELDS = ["date", "account", "equity", "cash", "open", "shadow_open", "pending"]
CATS = {"core": "crypto", "test": "stock"}


def accounts():
    return [(s, c) for s in STRATEGIES for c in CATS]


def acc_key(s, c):
    return f"{s}|{c}"


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def new_state(last_bar, last_close, today):
    return dict(version=1, started=today, last_bar=dict(last_bar), last_signal={},
                accounts={acc_key(s, c): dict(cash=START_BALANCE, open=[], shadow=[], pending=[]) for s, c in accounts()},
                bench={cat: dict(asset=k, start_date=last_bar[k], units=START_BALANCE * (1 - FEE[CATS[cat]]) / last_close[k])
                       for cat, k in BENCHMARK.items()})


def save_state(state):
    DATA.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def _append(path, fields, rows):
    if not rows:
        return
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerows(rows)


def append_trades(rows):
    _append(DATA / "trades.csv", TRADE_FIELDS, rows)


def append_signals(rows):
    _append(DATA / "signals.csv", SIGNAL_FIELDS, rows)


def append_equity(rows):
    _append(DATA / "equity.csv", EQUITY_FIELDS, rows)


def save_ai(day, payload):
    (DATA / "ai").mkdir(parents=True, exist_ok=True)
    f = DATA / "ai" / f"{day}.json"
    old = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    f.write_text(json.dumps(old + payload, ensure_ascii=False, indent=1), encoding="utf-8")


def _read(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _book_stats(rows):
    n = len(rows)
    pnl = [float(r["pnl"]) for r in rows]
    rs = [float(r["r"]) for r in rows]
    gw, gl = sum(x for x in pnl if x > 0), -sum(x for x in pnl if x <= 0)
    return dict(trades=n, win_rate=round(sum(x > 0 for x in pnl) / n, 3) if n else None,
                profit_factor=round(gw / gl, 2) if gl else None, sum_r=round(sum(rs), 2),
                avg_r=round(sum(rs) / n, 3) if n else None, pnl=round(sum(pnl), 2))


def stats(state, last_close, budget):
    trades, eq = _read(DATA / "trades.csv"), _read(DATA / "equity.csv")
    out = dict(generated=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), started=state["started"],
               budget=budget, accounts={}, benchmark={})
    for s, c in accounts():
        k = acc_key(s, c)
        A = state["accounts"][k]
        curve = [float(r["equity"]) for r in eq if r["account"] == k]
        peak, dd = START_BALANCE, 0.0
        for v in curve:
            peak = max(peak, v)
            dd = min(dd, v / peak - 1)
        real = [r for r in trades if r["account"] == k and r["book"] == "real"]
        shadow = [r for r in trades if r["account"] == k and r["book"] == "shadow"]
        sh = _book_stats(shadow)
        equity = curve[-1] if curve else START_BALANCE
        out["accounts"][k] = dict(
            strategy=s, label=STRATEGIES[s]["label"], category=c, equity=round(equity, 2), cash=round(A["cash"], 2),
            roi=round(equity / START_BALANCE - 1, 4), max_dd=round(dd, 4), open=len(A["open"]),
            pending=len(A["pending"]), real=_book_stats(real),
            to_verdict=max(0, MIN_TRADES_FOR_VERDICT - len(real)),
            shadow=dict(**sh, open=len(A["shadow"]),
                        # сума R вето-угод зі знаком мінус: > 0 → вето вберегло від збитків, < 0 → відрізало прибуток
                        veto_value_r=round(-sh["sum_r"], 2)))
    for cat, b in state["bench"].items():
        px = last_close.get(b["asset"])
        if px:
            out["benchmark"][cat] = dict(asset=b["asset"], since=b["start_date"], roi=round(b["units"] * px / START_BALANCE - 1, 4))
    (DATA / "stats.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out
