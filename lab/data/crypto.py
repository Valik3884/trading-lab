"""Денні свічки крипти (UTC). Основне — OKX spot, резерв — Coinbase.

Свічка: {"date": "YYYY-MM-DD", "o", "h", "l", "c", "v"}. Лише ЗАКРИТІ свічки.
"""
import datetime as dt
import time

from .http import get_json

UTC = dt.timezone.utc


def _day(ms):
    return dt.datetime.fromtimestamp(int(ms) / 1000, UTC).date().isoformat()


def okx_daily(inst, start, end=None):
    """history-candles віддає по 100 записів від новіших до старіших; 'after' = раніше за мітку."""
    end = end or dt.date.today()
    after = int(dt.datetime.combine(end + dt.timedelta(days=1), dt.time(), UTC).timestamp() * 1000)
    out = {}
    while True:
        rows = get_json(f"https://www.okx.com/api/v5/market/history-candles"
                        f"?instId={inst}&bar=1Dutc&limit=100&after={after}")["data"]
        if not rows:
            break
        for ts, o, h, l, c, v, *rest in rows:
            if rest and rest[-1] != "1":          # confirm != 1 → свічка ще не закрита
                continue
            out[_day(ts)] = dict(date=_day(ts), o=float(o), h=float(h), l=float(l), c=float(c), v=float(v))
        oldest = int(rows[-1][0])
        if _day(oldest) <= start.isoformat():
            break
        after = oldest
        time.sleep(0.12)
    return [out[d] for d in sorted(out) if start.isoformat() <= d <= end.isoformat()]


def coinbase_daily(product, start, end=None):
    """Резерв: Coinbase Exchange, по 300 свічок за запит."""
    end = end or dt.date.today()
    out, cur = {}, start
    while cur <= end:
        to = min(cur + dt.timedelta(days=299), end)
        rows = get_json(f"https://api.exchange.coinbase.com/products/{product}/candles"
                        f"?granularity=86400&start={cur}&end={to}")
        for ts, l, h, o, c, v in rows:
            d = dt.datetime.fromtimestamp(ts, UTC).date().isoformat()
            out[d] = dict(date=d, o=o, h=h, l=l, c=c, v=v)
        cur = to + dt.timedelta(days=1)
        time.sleep(0.2)
    today = dt.date.today().isoformat()
    return [out[d] for d in sorted(out) if d < today]   # сьогоднішня свічка не закрита


def daily(asset, start, end=None):
    try:
        bars = okx_daily(asset["okx"], start, end)
        if len(bars) > 30:
            return bars, "okx"
    except Exception as e:                              # noqa: BLE001 — переходимо на резерв
        print(f"  OKX {asset['key']}: {e} → Coinbase")
    return coinbase_daily(asset["coinbase"], start, end), "coinbase"
