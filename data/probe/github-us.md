# Перевірка API — github-us 2026-12-29T07:47:17+00:00 {'country': 'US', 'region': 'Virginia', 'org': 'AS8075 Microsoft Corporation'}

| Статус | Код | мс | Джерело | Примітка |
|---|---|---|---|---|
| BLOCK | 451 | 253 | Binance spot | {   "code": 0,   "msg": "Service unavailable from a restricted location according to 'b. Eligibility' in https://www.bin |
| OK | 200 | 798 | Binance (дзеркало data-api) | 3 свічок |
| BLOCK | 403 | 191 | Bybit spot | {     error:The Amazon CloudFront distribution is configured to block access from your country } |
| OK | 200 | 48 | Coinbase Exchange | 350 свічок |
| OK | 200 | 48 | Kraken | 721 записів |
| OK | 200 | 291 | OKX spot | 3 записів |
| OK | 200 | 77 | CoinGecko | 180 свічок |
| OK | 200 | 210 | Hyperliquid свічки | 11 свічок |
| OK | 200 | 29 | BNB на Coinbase | 350 свічок |
| OK | 200 | 129 | BNB на Kraken | є |
| OK | 200 | 198 | BNB на OKX | 3 записів |
| OK | 200 | 211 | BNB на Hyperliquid | 11 свічок |
| BLOCK | 451 | 209 | Binance futures funding | {   "code": 0,   "msg": "Service unavailable from a restricted location according to 'b. Eligibility' in https://www.bin |
| BLOCK | 403 | 87 | Bybit funding | {     error:The Amazon CloudFront distribution is configured to block access from your country } |
| OK | 200 | 196 | OKX funding (історія) | 3 записів |
| OK | 200 | 205 | OKX open interest | 1 записів |
| OK | 200 | 496 | Hyperliquid funding + OI | 235 активів |
| OK | 200 | 201 | Hyperliquid історія funding | 72 свічок |
| OK | 200 | 336 | Fear & Greed (alternative.me) | 3 записів |
| BAD | 200 | 380 | Stooq CSV | <!DOCTYPE html><html><head><meta charset="utf-8"><meta name= |
| OK | 200 | 131 | Yahoo chart API | 1 записів |
| OK | 200 | 74 | Alpha Vantage (демо-ключ) | 100 записів |
| KEY | 403 | 84 | Tiingo (без ключа) | HTTP 403: сервер відповідає, потрібен безкоштовний ключ |
| KEY | 401 | 137 | Finnhub (без ключа) | HTTP 401: сервер відповідає, потрібен безкоштовний ключ |
| LIMIT | 429 | 12143 | GDELT | Please limit requests to one every 5 seconds or contact kalev.leetaru5@gmail.com for larger queries. All high-traffic us |
| OK | 200 | 547 | Google News RSS | 104 новин |
| OK | 200 | 119 | Yahoo Finance RSS | 18 новин |
| LIMIT | 429 | 72 | CoinDesk RSS | <!DOCTYPE html><html lang="en" data-astro-cid-4wdtffzm><head><meta charset="utf-8"><meta name="viewport" content="width= |
| OK | 200 | 43 | Cointelegraph RSS | 30 новин |
| KEY | 403 | 79 | CryptoPanic (без ключа) | HTTP 403: сервер відповідає, потрібен безкоштовний ключ |
