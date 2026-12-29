"""Механіка позицій — ОДНА для бектесту і живого запуску (щоб живі результати можна було порівнювати з історією).

Позиція (dict): asset, dir (+1 LONG / −1 SHORT), entry, qty, notional, stop, best, risk0, fee_in, funding, bars,
exit_open, strength, signal_date, entry_date, capped.
"""
from .config import FEE, MAX_TOTAL_NOTIONAL, SLIPPAGE

MIN_FILL = 0.25          # угоду, урізану «без плеча» більш ніж на 75%, не відкриваємо


def risk_now(p):
    """Поточний ризик позиції: від входу до стопу (рухомий стоп у плюсі → 0)."""
    return max(0.0, p["dir"] * (p["entry"] - p["stop"])) * p["qty"]


def prefilter(st, kind, s, opened, cash):
    """Причина відмови або None. s — сигнал бази з полем asset."""
    if s["direction"] not in st["directions"][kind]:
        return "напрямок заборонений"
    if s["strength"] < st["min_strength"]:
        return "слабкий сигнал"
    if s["atr_pct"] > st["extreme_vol_mult"] * s["atr_med90"]:
        return "екстремальна волатильність"
    if any(p["asset"] == s["asset"] for p in opened):
        return "актив уже в позиції"
    if len(opened) >= st["max_open"]:
        return "ліміт позицій"
    if sum(risk_now(p) for p in opened) + cash * st["risk_per_trade"] > cash * st["max_category_risk"] + 1e-9:
        return "ліміт ризику категорії"
    return None


def size(st, kind, s, opened, cash, price, day):
    """(позиція, None) або (None, причина). price — ціна входу до прослизання."""
    dr = 1 if s["direction"] == "LONG" else -1
    entry = price * (1 + dr * SLIPPAGE[kind])
    want = cash * st["risk_per_trade"] / (s["stop_dist"] / entry)
    room = cash * st.get("notional_cap", MAX_TOTAL_NOTIONAL) - sum(p["notional"] for p in opened)
    notional = min(want, room)
    if notional < MIN_FILL * want:
        return None, "немає місця (без плеча)"
    qty = notional / entry
    return dict(asset=s["asset"], dir=dr, strength=s["strength"], signal_date=s["date"], entry_date=day,
                entry=entry, qty=qty, notional=notional, stop=entry - dr * s["stop_dist"], best=entry,
                risk0=qty * s["stop_dist"], fee_in=notional * FEE[kind], funding=0.0, bars=0,
                capped=notional < want - 1e-9, exit_open=False), None


def step(p, bar, ind, kind, model, hold, funding_rate):
    """Одна закрита денна свічка для позиції. → ((ціна, причина) | None, зміна cash від funding).

    bar: o, h, l, c; ind: atr, sma5, rsi2 на закритті цієї свічки; funding_rate: сума за добу (+ → лонг платить).
    """
    o, h, l, c = bar["o"], bar["h"], bar["l"], bar["c"]
    ex = None
    if p["exit_open"]:
        ex = (o, "відскок")
    elif p["bars"] > 0 and p["dir"] * (o - p["stop"]) <= 0:
        ex = (o, "геп через стоп")
    elif (l <= p["stop"]) if p["dir"] > 0 else (h >= p["stop"]):
        trailed = model["model"] == "trend" and p["dir"] * (p["stop"] - p["entry"]) > 0
        ex = (p["stop"], "рухомий стоп" if trailed else "стоп")
    fund = 0.0
    if kind == "crypto":
        fund = -p["dir"] * funding_rate * p["qty"] * c
        p["funding"] += fund
    p["bars"] += 1
    if not ex and p["bars"] >= hold:
        ex = (c, "час")
    if not ex:
        if model["model"] == "trend":                       # рухомий стоп — діє з наступної свічки
            p["best"] = max(p["best"], c) if p["dir"] > 0 else min(p["best"], c)
            new = p["best"] - p["dir"] * model["trail_atr"] * ind["atr"]
            p["stop"] = max(p["stop"], new) if p["dir"] > 0 else min(p["stop"], new)
        else:                                               # відскок — продаж на наступному відкритті
            rule = model["exit_rule"]
            if (rule == "sma5" and c > ind["sma5"]) or (rule == "rsi2>65" and ind["rsi2"] > 65):
                p["exit_open"] = True
    return ex, fund


def close(p, day, px, why, kind):
    """→ (запис угоди, зміна cash). Комісія входу вже списана при відкритті."""
    px *= 1 - p["dir"] * SLIPPAGE[kind]
    gross = p["dir"] * p["qty"] * (px - p["entry"])
    fee_out = p["qty"] * px * FEE[kind]
    pnl = gross - p["fee_in"] - fee_out + p["funding"]
    t = dict(asset=p["asset"], side="LONG" if p["dir"] > 0 else "SHORT", strength=p["strength"],
             signal_date=p["signal_date"], entry_date=p["entry_date"], exit_date=day, days=p["bars"],
             entry=round(p["entry"], 6), exit=round(px, 6), notional=round(p["notional"], 2),
             risk=round(p["risk0"], 4), capped=p["capped"], fees=round(p["fee_in"] + fee_out, 4),
             funding=round(p["funding"], 4), pnl=round(pnl, 4), r=round(pnl / p["risk0"], 3), exit_reason=why)
    return t, gross - fee_out


def unrealized(p, price):
    return p["dir"] * p["qty"] * (price - p["entry"])
