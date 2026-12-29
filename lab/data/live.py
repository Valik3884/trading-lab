"""Живі дані для щоденного запуску й пакета ШІ (без ключів)."""
import datetime as dt
import email.utils
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .http import UA, get_json

UTC = dt.timezone.utc


def okx_price(inst):
    return float(get_json(f"https://www.okx.com/api/v5/market/ticker?instId={inst}")["data"][0]["last"])


def okx_oi_change(ccy, days=7):
    """Зміна відкритого інтересу (у $) за N днів, частка. None — якщо даних немає."""
    rows = get_json(f"https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-volume?ccy={ccy}&period=1D")["data"]
    if len(rows) <= days:
        return None
    now, then = float(rows[0][1]), float(rows[days][1])           # від новіших до старіших
    return round(now / then - 1, 4) if then else None


def fear_greed(days=7):
    rows = get_json(f"https://api.alternative.me/fng/?limit={days}")["data"]
    return [dict(date=dt.datetime.fromtimestamp(int(r["timestamp"]), UTC).date().isoformat(),
                 value=int(r["value"]), label=r["value_classification"]) for r in rows]


def news(query, hours=48, limit=8):
    """Заголовки Google News RSS за останні N годин: [{title, source, at}]."""
    q = urllib.parse.quote(f"{query} when:2d")
    url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    raw = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20).read()
    cutoff = dt.datetime.now(UTC) - dt.timedelta(hours=hours)
    out = []
    for it in ET.fromstring(raw).findall(".//item"):
        try:
            at = email.utils.parsedate_to_datetime(it.findtext("pubDate"))
        except (TypeError, ValueError):
            continue
        if at < cutoff:
            continue
        title = (it.findtext("title") or "").strip()
        src = it.findtext("source") or ""
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        out.append(dict(title=title[:200], source=src[:60], at=at.astimezone(UTC).strftime("%Y-%m-%d %H:%M")))
    out.sort(key=lambda x: x["at"], reverse=True)
    seen, uniq = set(), []
    for n in out:
        key = n["title"].lower()[:60]
        if key not in seen:
            seen.add(key)
            uniq.append(n)
    return uniq[:limit]
