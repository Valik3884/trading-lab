"""Виклик Claude через Batch API (−50% ціни) з жорсткою JSON-схемою, облік витрат і ліміти бюджету.

Бюджет Trading Lab окремий від Betting Lab: $5 на календарний місяць і $0.25 на день (config).
Немає ключа ANTHROPIC_API_KEY → NoKey (запуск триває без ШІ, сигнали позначаються ai_status=no_key).
"""
import datetime as dt
import json
import os
import time
from pathlib import Path

from . import prompt
from .config import DAILY_AI_CAP, EFFORT, EST_COST_PER_SIGNAL, MODEL, MONTHLY_AI_CAP

MAX_TOKENS = 8000
PRICE_IN, PRICE_OUT = 1.00 / 1e6, 5.00 / 1e6     # Sonnet 5.5 Batch: $2/$10 за 1M × 50%
LEDGER = Path(__file__).resolve().parents[1] / "data" / "spend.json"


class NoKey(RuntimeError):
    pass


class BudgetExhausted(RuntimeError):
    pass


def _now():
    return dt.datetime.now(dt.timezone.utc)


def ledger():
    try:
        return json.loads(LEDGER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"total": 0.0, "days": {}, "months": {}, "batches": []}


def spent():
    L, now = ledger(), _now()
    return L["days"].get(now.strftime("%Y-%m-%d"), 0.0), L["months"].get(now.strftime("%Y-%m"), 0.0)


def budget_left():
    day, month = spent()
    return max(0.0, min(DAILY_AI_CAP - day, MONTHLY_AI_CAP - month))


def _record(batch_id, cost, n, tin, tout):
    L, now = ledger(), _now()
    d, m = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    L["total"] = round(L["total"] + cost, 6)
    L["days"][d] = round(L["days"].get(d, 0.0) + cost, 6)
    L["months"][m] = round(L["months"].get(m, 0.0) + cost, 6)
    L["batches"].append(dict(id=batch_id, at=now.isoformat(timespec="seconds"), requests=n, input_tokens=tin,
                             output_tokens=tout, cost_usd=round(cost, 6)))
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(L, ensure_ascii=False, indent=1), encoding="utf-8")


def request_params(pkg):
    return dict(model=MODEL, max_tokens=MAX_TOKENS, system=prompt.SYSTEM,
                output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": prompt.SCHEMA}},
                messages=[{"role": "user", "content": prompt.user_message(pkg)}])


def review(pkgs, poll_every=30, max_wait=3 * 3600):
    """{id: вердикт | {'_error': ...}}, вартість, скільки пакетів не влізло в бюджет.

    pkgs уже відсортовані за пріоритетом (найсильніші сигнали першими).
    """
    if not pkgs:
        return {}, 0.0, 0
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise NoKey("ANTHROPIC_API_KEY не задано")
    allowed = int(budget_left() / EST_COST_PER_SIGNAL)
    if allowed <= 0:
        day, month = spent()
        raise BudgetExhausted(f"бюджет ШІ вичерпано: сьогодні ${day:.3f}/{DAILY_AI_CAP}, місяць ${month:.3f}/{MONTHLY_AI_CAP}")
    cut = max(0, len(pkgs) - allowed)
    pkgs = pkgs[:allowed]

    import anthropic                                 # імпорт тут: без ключа модуль не потрібен
    client = anthropic.Anthropic()
    reqs = [{"custom_id": p["id"], "params": request_params(p)} for p in pkgs]
    batch = client.messages.batches.create(requests=reqs)
    print(f"Batch {batch.id}: {len(reqs)} запитів")
    t0 = time.time()
    while client.messages.batches.retrieve(batch.id).processing_status != "ended":
        if time.time() - t0 > max_wait:
            client.messages.batches.cancel(batch.id)
            raise RuntimeError("batch не завершився за 3 год — скасовано")
        time.sleep(poll_every)

    out, tin, tout = {}, 0, 0
    for r in client.messages.batches.results(batch.id):
        if r.result.type != "succeeded":
            out[r.custom_id] = {"_error": r.result.type}
            continue
        msg = r.result.message
        u = msg.usage
        tin += u.input_tokens + (u.cache_read_input_tokens or 0) + (u.cache_creation_input_tokens or 0)
        tout += u.output_tokens
        if msg.stop_reason in ("refusal", "max_tokens"):
            out[r.custom_id] = {"_error": msg.stop_reason}
            continue
        text = next((x.text for x in msg.content if x.type == "text"), "")
        try:
            out[r.custom_id] = prompt.normalize(json.loads(text))
        except (json.JSONDecodeError, TypeError, ValueError):
            out[r.custom_id] = {"_error": "invalid_json"}
    cost = tin * PRICE_IN + tout * PRICE_OUT
    _record(batch.id, cost, len(reqs), tin, tout)
    print(f"ШІ: {int(time.time() - t0)} с, токени {tin}/{tout}, ${cost:.4f}")
    return out, cost, cut
