"""Репетиція живого циклу на історії: run_daily викликається день за днем, ніби о 09:00 Варшави.

  python -m tests.replay low      ШІ-заглушка завжди LOW → реальні угоди мають ЗБІГТИСЯ з бектестом (той самий період)
  python -m tests.replay ladder   ШІ-заглушка дає LOW/MEDIUM/HIGH/CRITICAL по черзі → перевірка сходинок вето і тіньових угод

Пише лише в тимчасову папку; data/ репозиторію не чіпає. Потрібен кеш історії з `python -m lab.backtest final`.
"""
import csv
import datetime as dt
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

from lab import backtest, journal, llm, run_daily
from lab.config import ASSETS, MODELS, STRATEGIES

START, END = backtest.OOS
LEVELS = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]


def main(mode):
    tmp = Path(tempfile.mkdtemp(prefix="tl-replay-"))
    journal.DATA, journal.STATE, llm.LEDGER = tmp, tmp / "state.json", tmp / "spend.json"
    hist, fund, _ = backtest.load(until=END)
    calls = Counter()

    def ai(pkgs):
        out = {}
        for p in pkgs:
            lvl = "LOW" if mode == "low" else LEVELS[calls["n"] % 4]
            calls["n"] += 1
            calls[lvl] += 1
            out[p["id"]] = dict(risk_level=lvl, verdict="VETO" if lvl in ("HIGH", "CRITICAL") else "CONFIRM",
                                confidence=5, news_impact="NONE", key_risks=[], summary="заглушка", devils_advocate="—")
        return out

    # стан на старт: рахунки з $100, останні свічки — напередодні START (як у бектесті: позицій немає)
    day = dt.date.fromisoformat(START)
    end = dt.date.fromisoformat(END) + dt.timedelta(days=1)
    first = True
    while day <= end:
        d = day.isoformat()
        cut = {k: [b for b in v if b["date"] < d] for k, v in hist.items()}
        nxt = {k: next((b for b in v if b["date"] == d), None) for k, v in hist.items()}
        if first:   # ініціалізація: «вчора» = день перед START
            last = {k: v[-1]["date"] for k, v in cut.items()}
            close = {k: v[-1]["c"] for k, v in cut.items()}
            journal.save_state(journal.new_state(last, close, d))
            first = False
        run_daily.main(today=d, hist=cut, price=lambda k: nxt[k]["o"], ai=ai, funding=fund, quiet=True)
        day += dt.timedelta(days=1)

    trades = list(csv.DictReader(open(tmp / "trades.csv", encoding="utf-8"))) if (tmp / "trades.csv").exists() else []
    stats = json.loads((tmp / "stats.json").read_text(encoding="utf-8"))
    print(f"Репетиція {START} … {END}, режим {mode}, викликів ШІ {calls['n']} {dict(calls)}; дані: {tmp}")
    for k, a in stats["accounts"].items():
        print(f"  {k:22} баланс ${a['equity']:7.2f}  реальних {a['real']['trades']:3}  тіньових {a['shadow']['trades']:3} "
              f"(відкр. {a['shadow']['open']})  користь вето {a['shadow']['veto_value_r']:+.2f}R")
    if mode == "low":
        bt = [r for r in csv.DictReader(open(backtest.OUT / "trades.csv", encoding="utf-8")) if r["period"] == "oos"]
        key = lambda r: (r["strategy"], r["category"], r["asset"], r["signal_date"], r["entry_date"])
        live_keys = {key(r) for r in trades if r["book"] == "real"}
        bt_keys = {key(r) for r in bt if r["exit_reason"] != "кінець періоду"}
        live_closed = {key(r) for r in trades if r["book"] == "real"}
        missing, extra = bt_keys - live_keys, live_closed - {key(r) for r in bt}
        print(f"Звірка з бектестом OOS: угод у бектесті (закритих) {len(bt_keys)}, у репетиції {len(live_closed)}, "
              f"бракує {len(missing)}, зайвих {len(extra)}")
        for m in sorted(missing)[:10]:
            print("  бракує:", m)
        for m in sorted(extra)[:10]:
            print("  зайва:", m)
        pnl_bt = {key(r): float(r["pnl"]) for r in bt}
        diffs = [abs(float(r["pnl"]) - pnl_bt[key(r)]) for r in trades if r["book"] == "real" and key(r) in pnl_bt]
        print(f"Макс. розбіжність P&L однієї угоди: ${max(diffs or [0]):.6f}")
    else:
        veto = Counter((r["strategy"], r["ai_risk"]) for r in trades if r["book"] == "shadow")
        real = Counter((r["strategy"], r["ai_risk"]) for r in trades if r["book"] == "real")
        for s, st in STRATEGIES.items():
            bad = [lvl for lvl in LEVELS if (lvl in st["veto_on"] and real[(s, lvl)]) or (lvl not in st["veto_on"] and veto[(s, lvl)])]
            print(f"  {s:13} вето на {st['veto_on']}: тіньові {dict((l, veto[(s, l)]) for l in LEVELS)}  "
                  f"реальні {dict((l, real[(s, l)]) for l in LEVELS)}  → {'OK' if not bad else 'ПОМИЛКА ' + str(bad)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "low")
