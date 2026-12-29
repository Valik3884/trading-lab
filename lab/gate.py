"""Запуск о 09:00 за Варшавою. Cron у GitHub — лише UTC, тому стоять кілька cron (07:00, 08:00 і резерв 10:00 UTC):
влітку (UTC+2) спрацьовує 07:00, взимку (UTC+1) — 08:00; решта пропускається, бо сьогодні вже був запуск."""
import datetime as dt
import json
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import RUN_LOCAL_HOUR

MARK = Path(__file__).resolve().parents[1] / "data" / "last_run.json"
TZ = ZoneInfo("Europe/Warsaw")


def today():
    return dt.datetime.now(TZ).strftime("%Y-%m-%d")


def done_today():
    try:
        return json.loads(MARK.read_text(encoding="utf-8")).get("date") == today()
    except (OSError, ValueError):
        return False


def mark_done():
    MARK.parent.mkdir(parents=True, exist_ok=True)
    MARK.write_text(json.dumps({"date": today(), "at": dt.datetime.now(TZ).isoformat(timespec="minutes")}), encoding="utf-8")


if __name__ == "__main__":
    now = dt.datetime.now(TZ)
    ok = now.hour >= RUN_LOCAL_HOUR and not done_today()
    print(f"Варшава {now:%Y-%m-%d %H:%M} → {'запуск' if ok else 'пропуск'}")
    if out := os.environ.get("GITHUB_OUTPUT"):
        with open(out, "a") as f:
            f.write(f"run={'true' if ok else 'false'}\n")
    sys.exit(0)
