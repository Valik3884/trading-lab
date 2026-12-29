"""Funding rate. Історія для бектесту — Hyperliquid (погодинний, з 06.2023); щоденний запуск — OKX."""
import datetime as dt
import time
from collections import defaultdict

from .http import get_json

UTC = dt.timezone.utc


def hl_funding_daily(coin, start, end=None):
    """{date: сума погодинних ставок за UTC-добу}. +0.0003 = лонг платить 0.03% від позиції за добу."""
    end = end or dt.date.today()
    t = int(dt.datetime.combine(start, dt.time(), UTC).timestamp() * 1000)
    stop = int(dt.datetime.combine(end + dt.timedelta(days=1), dt.time(), UTC).timestamp() * 1000)
    day = defaultdict(float)
    while t < stop:
        rows = get_json("https://api.hyperliquid.xyz/info", {"type": "fundingHistory", "coin": coin, "startTime": t})
        if not rows:
            break
        for r in rows:
            if r["time"] < stop:
                day[dt.datetime.fromtimestamp(r["time"] / 1000, UTC).date().isoformat()] += float(r["fundingRate"])
        if len(rows) < 500:
            break
        t = rows[-1]["time"] + 1
        time.sleep(1.1)                                 # ліміт Hyperliquid
    return dict(sorted(day.items()))


def okx_funding_recent(inst_swap):
    """Останні ~100 виплат (кожні 8 год) для щоденного запуску: {date: сума за добу}."""
    rows = get_json(f"https://www.okx.com/api/v5/public/funding-rate-history?instId={inst_swap}&limit=100")["data"]
    day = defaultdict(float)
    for r in rows:
        day[dt.datetime.fromtimestamp(int(r["fundingTime"]) / 1000, UTC).date().isoformat()] += float(r["realizedRate"] or r["fundingRate"])
    return dict(sorted(day.items()))
