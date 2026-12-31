"""Перевірка розкладу і gate на зимовому й літньому часі: python -m tests.test_schedule"""
import datetime as dt
import json
import re
import sys
import tempfile
from pathlib import Path
from zoneinfo import ZoneInfo

from lab import gate
from lab.config import RUN_LOCAL_HOUR

TZ = ZoneInfo("Europe/Warsaw")
ROOT = Path(__file__).resolve().parents[1]
WINTER, SUMMER = dt.date(2026, 12, 30), dt.date(2027, 7, 15)
WANT = ("09:07", "09:37", "10:17", "10:47")
CASES = 0


def check(cond, msg):
    global CASES
    CASES += 1
    assert cond, msg


def main():
    yml = (ROOT / ".github" / "workflows" / "daily.yml").read_text(encoding="utf-8")
    crons = re.findall(r'cron:\s*"(\d+) (\d+) \* \* \*"', yml)
    check(len(crons) >= 4, "замало cron")
    check(all(int(m) != 0 for m, _ in crons), "cron рівно о :00 — GitHub їх часто пропускає")
    # Зовнішні будильники: workflow_dispatch без force проходить ту саму перевірку gate (без дублів)
    check("workflow_dispatch:" in yml and "force:" in yml, "немає workflow_dispatch з параметром force")
    check('= "workflow_dispatch" ]; then python -m lab.gate' in yml, "виклик через API обходить gate → можливі дублі")
    check("inputs.force" in yml, "force не перевіряється")


    # 1. Потрібні спроби є і взимку, і влітку; жодна не переходить на інший день
    for day in (WINTER, SUMMER):
        local = []
        for m, h in crons:
            t = dt.datetime(day.year, day.month, day.day, int(h), int(m), tzinfo=dt.timezone.utc).astimezone(TZ)
            check(t.date() == day, f"cron {h}:{m} UTC переходить на інший день за Варшавою")
            local.append(t)
        passing = sorted(t.strftime("%H:%M") for t in local if t.hour >= RUN_LOCAL_HOUR)
        for w in WANT:
            check(w in passing, f"{day}: немає спроби {w} → {passing}")
        check(passing[0] == "09:07", f"{day}: перша спроба має бути 09:07 → {passing}")

    # 2. Свіжий стан репозиторію на старті (захист від дубля з черги)
    check(re.search(r"actions/checkout@v\d+\s*\n\s*with:\s*\n\s*ref:\s*main", yml), "checkout без ref: main")

    # 3. Gate: дата за Варшавою, другий запуск того ж дня — пропуск
    with tempfile.TemporaryDirectory() as tmp:
        real = gate.MARK
        gate.MARK = Path(tmp) / "last_run.json"
        try:
            check(not gate.done_today(), "без last_run.json день не має вважатися відпрацьованим")
            gate.mark_done()
            check(gate.done_today(), "після mark_done день має вважатися відпрацьованим")
            gate.MARK.write_text(json.dumps({"date": "2000-01-01"}), encoding="utf-8")
            check(not gate.done_today(), "стара дата не має блокувати сьогоднішній запуск")
        finally:
            gate.MARK = real
    check(len(gate.today()) == 10, "gate.today() має бути YYYY-MM-DD")
    print(f"OK: {CASES} перевірок розкладу і gate")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
