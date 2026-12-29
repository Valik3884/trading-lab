"""Разова перевірка ключа і ШІ: один справжній запит (~$0.01) на останньому сигналі BTC. Журнал угод не чіпає.

  python -m lab.ai_check
"""
import datetime as dt
import json

from . import baseline, journal, llm, run_daily
from .config import ASSETS, MODELS
from .data import crypto


def main():
    a = next(x for x in ASSETS if x["key"] == "BTC")
    bars, _ = crypto.daily(a, dt.date.today() - dt.timedelta(days=400))
    f, sigs = baseline.signals(bars, "crypto", MODELS["crypto"])
    d = sorted(sigs)[-1]
    s = dict(sigs[d], asset="BTC", date=d)
    pkg = run_daily.package(f"check-{d}-BTC", s, a, f, f["date"].index(d), run_daily.context(a))
    print(f"Сигнал для перевірки: {s['direction']} BTC за {d}, сила {s['strength']}; новин у пакеті: {len(pkg.get('news_48h', []))}")
    out, cost, _ = llm.review([pkg])
    v = out[pkg["id"]]
    print(json.dumps(v, ensure_ascii=False, indent=1))
    print(f"Вартість: ${cost:.4f}")
    journal.save_ai(f"check-{dt.date.today()}", [dict(package=pkg, verdict=v)])
    if "_error" in v:
        raise SystemExit(f"ШІ повернув помилку: {v['_error']}")


if __name__ == "__main__":
    main()
