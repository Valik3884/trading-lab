"""HTTP з повторами і локальним кешем (.cache/ у .gitignore)."""
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

UA = {"User-Agent": "trading-lab/0.2 (virtual research bot)"}
CACHE = Path(__file__).resolve().parents[2] / ".cache" / "history"
RETRY_CODES = {429, 500, 502, 503, 504}


def get_json(url, body=None, tries=5, pause=1.5):
    data = json.dumps(body).encode() if body is not None else None
    headers = {**UA, "Content-Type": "application/json"} if data else UA
    for k in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in RETRY_CODES and k < tries - 1:
                time.sleep(pause * 2 ** k)
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if k < tries - 1:
                time.sleep(pause * 2 ** k)
                continue
            raise


def cached(name, fetch, max_age_hours=20):
    """Повертає збережене, якщо свіже; інакше викликає fetch() і зберігає."""
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{name}.json"
    if f.exists() and time.time() - f.stat().st_mtime < max_age_hours * 3600:
        return json.loads(f.read_text(encoding="utf-8"))
    data = fetch()
    f.write_text(json.dumps(data), encoding="utf-8")
    return data
