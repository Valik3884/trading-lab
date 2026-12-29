"""Збирає статичну сторінку для GitHub Pages у site/: index.html + data.json. Жодних ключів — лише журнали з data/.

  python -m lab.site                 з data/ репозиторію
  python -m lab.site <папка даних>   з іншої папки (напр. репетиції tests/replay.py) — для перевірки вигляду
"""
import csv
import json
import shutil
import sys
from pathlib import Path

from .config import BENCHMARK, MIN_TRADES_FOR_VERDICT, MONTHLY_AI_CAP, DAILY_AI_CAP, START_BALANCE, STRATEGIES

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
COLORS = {"conservative": "#2563EB", "balanced": "#0F9D74", "aggressive": "#E8590C", "bench": "#8A9099"}
CATS = ("core", "test")


def _csv(p):
    if not p.exists():
        return []
    with open(p, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _json(p, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def collect(data=ROOT / "data"):
    """Усі дані сторінки (той самий словник, що й data.json) — використовує і lab/notify.py."""
    state = _json(data / "state.json")
    stats = _json(data / "stats.json", {})
    spend = _json(data / "spend.json", {"days": {}, "months": {}})
    last = _json(data / "last_run.json", {})
    trades, signals, equity = _csv(data / "trades.csv"), _csv(data / "signals.csv"), _csv(data / "equity.csv")
    bt = _json(ROOT / "data" / "backtest" / "summary.json")
    sig = {s["id"]: s for s in signals}

    def ai(sid):
        s = sig.get(sid or "")
        if not s:
            return None
        return {k: s.get(k) or None for k in ("risk_level", "verdict", "confidence", "news_impact", "summary",
                                                "devils_advocate", "reasons", "ai_status")}

    cats = {}
    for cat in CATS:
        accs = []
        for s, cfg in STRATEGIES.items():
            a = (stats.get("accounts") or {}).get(f"{s}|{cat}") or {}
            accs.append(dict(strategy=s, label=cfg["label"], color=COLORS[s],
                             equity=a.get("equity", START_BALANCE), roi=a.get("roi", 0.0), max_dd=a.get("max_dd", 0.0),
                             real=a.get("real") or {"trades": 0}, shadow=a.get("shadow") or {"trades": 0, "open": 0},
                             open=a.get("open", 0), pending=a.get("pending", 0)))
        curves = {}
        for r in equity:
            acc, c = r["account"].split("|")
            if c == cat:
                curves.setdefault(acc, []).append([r["date"], round(float(r["equity"]), 2)])
        real = [t for t in trades if t["category"] == cat and t["book"] == "real"]
        ids = {s: {t["signal_id"] for t in real if t["strategy"] == s} for s in STRATEGIES}
        marginal = {}
        for more, less in (("balanced", "conservative"), ("aggressive", "balanced")):
            extra = [t for t in real if t["strategy"] == more and t["signal_id"] not in ids[less]]
            marginal[f"{more}|{less}"] = dict(n=len(extra), sum_r=round(sum(float(t["r"]) for t in extra), 2))
        cats[cat] = dict(bench=BENCHMARK[cat], bench_roi=((stats.get("benchmark") or {}).get(cat) or {}).get("roi"),
                         accounts=accs, curves=curves, marginal=marginal)

    items = []
    if state:
        for key, A in state["accounts"].items():
            s, cat = key.split("|")
            for book, typ in (("open", "open"), ("shadow", "shadow_open")):
                for p in A[book]:
                    items.append(dict(type=typ, strategy=s, category=cat, asset=p["asset"],
                                      side="LONG" if p["dir"] > 0 else "SHORT", date=p["entry_date"],
                                      entry=p["entry"], stop=p["stop"], last=p.get("last_price"),
                                      pnl=p.get("unrealized"), r=(p.get("unrealized") or 0) / p["risk0"] if p["risk0"] else None,
                                      notional=round(p["notional"], 2), days=p["bars"], strength=p["strength"],
                                      ai=ai(p.get("signal_id"))))
            for o in A["pending"]:
                items.append(dict(type="pending" if o["book"] == "real" else "shadow_pending", strategy=s, category=cat,
                                  asset=o["sig"]["asset"], side=o["sig"]["direction"], date=o["sig"]["date"],
                                  strength=o["sig"]["strength"], ai=ai(o.get("signal_id"))))
    for t in trades:
        items.append(dict(type="closed" if t["book"] == "real" else "shadow", strategy=t["strategy"], category=t["category"],
                          asset=t["asset"], side=t["side"], date=t["exit_date"], entry_date=t["entry_date"],
                          entry=_num(t["entry"]), exit=_num(t["exit"]), pnl=_num(t["pnl"]), r=_num(t["r"]),
                          days=int(t["days"]), exit_reason=t["exit_reason"], strength=int(t["strength"]),
                          notional=_num(t["notional"]), fees=_num(t["fees"]), funding=_num(t["funding"]),
                          ai=ai(t["signal_id"])))
    for sg in signals:
        for s in STRATEGIES:
            if "волатильн" in (sg.get(s) or ""):
                items.append(dict(type="filtered", strategy=s, category=sg["category"], asset=sg["asset"],
                                  side=sg["direction"], date=sg["id"][:10], strength=int(sg["strength"]),
                                  why=sg[s], ai=ai(sg["id"])))
    items.sort(key=lambda x: x["date"], reverse=True)

    backtest = None
    if bt:
        backtest = {per: {cat: dict(bench=bt[per]["benchmark"][cat],
                                    rows={s: {k: bt[per]["accounts"][s][cat][k] for k in
                                              ("roi", "max_dd", "trades", "win_rate", "profit_factor", "avg_r")}
                                          for s in STRATEGIES}) for cat in CATS}
                    for per in ("is", "oos")}
        backtest["period"] = dict(is_=[bt["is"]["start"], bt["is"]["end"]], oos=[bt["oos"]["start"], bt["oos"]["end"]])

    month = max(spend.get("months", {}).items(), default=(None, 0.0))[1] if spend.get("months") else 0.0
    out = dict(generated=stats.get("generated"), last_run=last.get("at"), started=(state or {}).get("started"),
               budget=dict(month=round(month, 4), monthly_cap=MONTHLY_AI_CAP, daily_cap=DAILY_AI_CAP,
                           calls=sum(b.get("requests", 0) for b in spend.get("batches", []))),
               start_balance=START_BALANCE, min_trades=MIN_TRADES_FOR_VERDICT, signals=len(signals),
               ai_signals=sum(1 for s in signals if s.get("ai_status") == "ok"),
               colors=COLORS, labels={s: c["label"] for s, c in STRATEGIES.items()},
               veto={s: list(c["veto_on"]) for s, c in STRATEGIES.items()},
               cats=cats, journal=items, backtest=backtest)
    return out


def build(data=ROOT / "data"):
    out = collect(data)
    items, signals = out["journal"], out["signals"]
    SITE.mkdir(exist_ok=True)
    for f in SITE.iterdir():                    # очищаємо вміст (саму папку може тримати локальний сервер)
        shutil.rmtree(f) if f.is_dir() else f.unlink()
    shutil.copy(ROOT / "web" / "index.html", SITE / "index.html")
    (SITE / "data.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    (SITE / ".nojekyll").write_text("")
    print(f"site/: {len(items)} записів журналу, сигналів {signals}")


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data")
