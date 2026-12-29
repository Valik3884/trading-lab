"""Крок 1: перевірка доступності безкоштовних API — локально і з серверів GitHub Actions (США).

python -m lab.probe            → data/probe/<де>.json і .md
Ключі не потрібні: для сервісів з ключем перевіряємо лише, що сервер відповідає (401/403 «потрібен ключ» ≠ геоблок).
"""
import json, os, sys, time, datetime as dt, urllib.request, urllib.error

UA = "Mozilla/5.0 (X11; Linux x86_64) trading-lab-probe/1.0"
NOW_MS = int(time.time() * 1000)


def j(t):
    return json.loads(t)


def has(path):
    """Перевірка: у JSON за шляхом є непорожні дані."""
    def f(t):
        d = j(t)
        for k in path:
            d = d[k]
        return bool(d), f"{len(d)} записів" if hasattr(d, "__len__") else str(d)[:40]
    return f


def kline_ok(t):
    d = j(t)
    return isinstance(d, list) and len(d) > 0, f"{len(d)} свічок"


def csv_ok(t):
    lines = [l for l in t.strip().splitlines() if l]
    ok = len(lines) > 2 and "," in lines[1] and "Date" in lines[0]
    return ok, f"{len(lines)-1} рядків" if ok else t[:60].replace("\n", " ")


def rss_ok(t):
    n = t.count("<item")
    return n > 0, f"{n} новин"


def key_needed(t):  # для сервісів з ключем: відповідь без ключа означає, що сервер досяжний
    return True, "сервер відповідає (потрібен безкоштовний ключ)"


def hl(body):
    return json.dumps(body).encode()


CHECKS = [
    # --- крипто: свічки
    ("crypto-candles", "Binance spot", "https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=3", None, kline_ok),
    ("crypto-candles", "Binance (дзеркало data-api)", "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=3", None, kline_ok),
    ("crypto-candles", "Bybit spot", "https://api.bybit.com/v5/market/kline?category=spot&symbol=BTCUSDT&interval=D&limit=3", None, has(["result", "list"])),
    ("crypto-candles", "Coinbase Exchange", "https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=86400", None, kline_ok),
    ("crypto-candles", "Kraken", "https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1440", None, has(["result", "XXBTZUSD"])),
    ("crypto-candles", "OKX spot", "https://www.okx.com/api/v5/market/candles?instId=BTC-USDT&bar=1Dutc&limit=3", None, has(["data"])),
    ("crypto-candles", "CoinGecko", "https://api.coingecko.com/api/v3/coins/bitcoin/ohlc?vs_currency=usd&days=30", None, kline_ok),
    ("crypto-candles", "Hyperliquid свічки", "https://api.hyperliquid.xyz/info",
     hl({"type": "candleSnapshot", "req": {"coin": "BTC", "interval": "1d", "startTime": NOW_MS - 10 * 86400000}}), kline_ok),
    ("crypto-bnb", "BNB на Coinbase", "https://api.exchange.coinbase.com/products/BNB-USD/candles?granularity=86400", None, kline_ok),
    ("crypto-bnb", "BNB на Kraken", "https://api.kraken.com/0/public/OHLC?pair=BNBUSD&interval=1440", None, lambda t: (not j(t).get("error") and len(j(t).get("result", {})) > 1, str(j(t).get("error") or "є"))),
    ("crypto-bnb", "BNB на OKX", "https://www.okx.com/api/v5/market/candles?instId=BNB-USDT&bar=1Dutc&limit=3", None, has(["data"])),
    ("crypto-bnb", "BNB на Hyperliquid", "https://api.hyperliquid.xyz/info",
     hl({"type": "candleSnapshot", "req": {"coin": "BNB", "interval": "1d", "startTime": NOW_MS - 10 * 86400000}}), kline_ok),
    # --- крипто: funding / open interest
    ("crypto-derivs", "Binance futures funding", "https://fapi.binance.com/fapi/v1/fundingRate?symbol=BTCUSDT&limit=3", None, kline_ok),
    ("crypto-derivs", "Bybit funding", "https://api.bybit.com/v5/market/funding/history?category=linear&symbol=BTCUSDT&limit=3", None, has(["result", "list"])),
    ("crypto-derivs", "OKX funding (історія)", "https://www.okx.com/api/v5/public/funding-rate-history?instId=BTC-USDT-SWAP&limit=3", None, has(["data"])),
    ("crypto-derivs", "OKX open interest", "https://www.okx.com/api/v5/public/open-interest?instType=SWAP&instId=BTC-USDT-SWAP", None, has(["data"])),
    ("crypto-derivs", "Hyperliquid funding + OI", "https://api.hyperliquid.xyz/info", hl({"type": "metaAndAssetCtxs"}), lambda t: (len(j(t)) == 2 and len(j(t)[1]) > 0, f"{len(j(t)[1])} активів")),
    ("crypto-derivs", "Hyperliquid історія funding", "https://api.hyperliquid.xyz/info",
     hl({"type": "fundingHistory", "coin": "BTC", "startTime": NOW_MS - 3 * 86400000}), kline_ok),
    # --- настрій ринку
    ("sentiment", "Fear & Greed (alternative.me)", "https://api.alternative.me/fng/?limit=3", None, has(["data"])),
    # --- акції / ETF
    ("stocks", "Stooq CSV", "https://stooq.com/q/d/l/?s=spy.us&i=d", None, csv_ok),
    ("stocks", "Yahoo chart API", "https://query1.finance.yahoo.com/v8/finance/chart/SPY?range=1mo&interval=1d", None, has(["chart", "result"])),
    ("stocks", "Alpha Vantage (демо-ключ)", "https://www.alphavantage.co/query?function=TIME_SERIES_DAILY&symbol=IBM&apikey=demo", None, has(["Time Series (Daily)"])),
    ("stocks", "Tiingo (без ключа)", "https://api.tiingo.com/tiingo/daily/spy/prices", None, key_needed),
    ("stocks", "Finnhub (без ключа)", "https://finnhub.io/api/v1/quote?symbol=AAPL", None, key_needed),
    # --- новини
    ("news", "GDELT", "https://api.gdeltproject.org/api/v2/doc/doc?query=bitcoin&mode=ArtList&maxrecords=5&format=json&timespan=2d", None, has(["articles"])),
    ("news", "Google News RSS", "https://news.google.com/rss/search?q=bitcoin&hl=en-US&gl=US&ceid=US:en", None, rss_ok),
    ("news", "Yahoo Finance RSS", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=NVDA&region=US&lang=en-US", None, rss_ok),
    ("news", "CoinDesk RSS", "https://www.coindesk.com/arc/outboundfeeds/rss/", None, rss_ok),
    ("news", "Cointelegraph RSS", "https://cointelegraph.com/rss", None, rss_ok),
    ("news", "CryptoPanic (без ключа)", "https://cryptopanic.com/api/developer/v2/posts/?public=true", None, key_needed),
]


def probe(name, url, body, check):
    req = urllib.request.Request(url, data=body, headers={"User-Agent": UA, "Accept": "*/*",
                                                          **({"Content-Type": "application/json"} if body else {})})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            code, text = r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        code, text = e.code, e.read().decode("utf-8", "replace")[:300]
    except Exception as e:
        return dict(status="ERR", code=None, ms=int((time.time() - t0) * 1000), note=f"{type(e).__name__}: {str(e)[:100]}")
    ms = int((time.time() - t0) * 1000)
    if check is key_needed:
        ok = code in (200, 401, 403) and "restricted location" not in text.lower() and "cloudfront" not in text.lower()
        note = f"HTTP {code}: " + ("сервер відповідає, потрібен безкоштовний ключ" if code in (401, 403) else "відповідає")
        return dict(status="KEY" if ok and code != 200 else ("OK" if ok else "BLOCK"), code=code, ms=ms, note=note)
    if code == 200:
        try:
            ok, note = check(text)
        except Exception as e:
            ok, note = False, f"не той формат: {text[:80]!r}"
        return dict(status="OK" if ok else "BAD", code=code, ms=ms, note=note)
    low = text.lower()
    geo = code in (451, 403) or "restricted" in low or "unavailable" in low or "country" in low
    return dict(status="BLOCK" if geo else ("LIMIT" if code == 429 else "FAIL"), code=code, ms=ms, note=text[:120].replace("\n", " "))


def main():
    where = "github-us" if os.environ.get("GITHUB_ACTIONS") else "local"
    loc = {}
    if where == "github-us":
        try:
            loc = json.loads(urllib.request.urlopen("https://ipinfo.io/json", timeout=10).read())
            loc = {k: loc.get(k) for k in ("country", "region", "org")}
        except Exception:
            pass
    rows = []
    for grp, name, url, body, check in CHECKS:
        r = probe(name, url, body, check)
        rows.append(dict(group=grp, name=name, **r))
        print(f"{r['status']:5s} {r['code'] or '-':>4} {r['ms']:>5}ms  {name:32s} {r['note']}")
    out = dict(where=where, location=loc, at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), results=rows)
    os.makedirs("data/probe", exist_ok=True)
    json.dump(out, open(f"data/probe/{where}.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    md = [f"# Перевірка API — {where} {out['at']} {loc}", "", "| Статус | Код | мс | Джерело | Примітка |", "|---|---|---|---|---|"]
    md += [f"| {r['status']} | {r['code'] or '-'} | {r['ms']} | {r['name']} | {r['note']} |" for r in rows]
    open(f"data/probe/{where}.md", "w", encoding="utf-8").write("\n".join(md) + "\n")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
