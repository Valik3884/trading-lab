"""Денні свічки акцій/ETF США з Yahoo chart API (ціни скориговані на спліти, без дивідендів).

Дати — торгові дні біржі (вихідні й свята відсутні самі собою, без помилок).
"""
import datetime as dt

from .http import get_json


def yahoo_daily(symbol, rng="5y"):
    d = get_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range={rng}&interval=1d")
    r = d["chart"]["result"][0]
    off = r["meta"].get("gmtoffset", -18000)
    q = r["indicators"]["quote"][0]
    today = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=off)).date().isoformat()
    out = []
    for i, ts in enumerate(r["timestamp"]):
        o, h, l, c, v = (q[k][i] for k in ("open", "high", "low", "close", "volume"))
        if None in (o, h, l, c):
            continue
        day = dt.datetime.fromtimestamp(ts + off, dt.timezone.utc).date().isoformat()
        if day >= today:                                # поточна сесія ще не закрита
            continue
        out.append(dict(date=day, o=o, h=h, l=l, c=c, v=v or 0))
    return out
