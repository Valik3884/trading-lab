"""Базова математична модель: один розрахунок на актив на день, спільний для 3 стратегій.

Сигнал рахується за ЗАКРИТОЮ денною свічкою i. Вхід — на відкритті наступної (i+1).
Сила 0–10 = сума балів (максимум 10):
  тренд   ціна з потрібного боку EMA200 (обов'язкова умова) .... 2
          EMA50 з потрібного боку EMA200 ......................... 1
  імпульс EMA20 з потрібного боку EMA50 .......................... 1
          MACD з потрібного боку сигнальної ...................... 1
          гістограма MACD зростає в бік угоди за 3 дні ........... 1
  RSI     у робочій зоні 45–68 (для SHORT дзеркально 32–55) ...... 2
          перекуплено > 75 (для SHORT < 25) ...................... −2
  місце   не далі 1 ATR від EMA20 (вхід на відкаті) .............. 1
          далі 3 ATR від EMA20 (наздоганяння) .................... −2
          пробій 20-денного максимуму (для SHORT мінімуму) ....... 1
Стоп = 1.5 × ATR(14) від входу. Ціль кожна стратегія ставить сама (rr × відстань до стопу).
"""
from . import indicators as ind
from .config import ATR_PERIOD, STOP_ATR, VOL_MEDIAN_DAYS

WARMUP = 210   # барів до першого сигналу (EMA200 + запас)


def prepare(bars):
    o = [b["o"] for b in bars]
    h = [b["h"] for b in bars]
    l = [b["l"] for b in bars]
    c = [b["c"] for b in bars]
    line, sig, hist = ind.macd(c)
    a = ind.atr(h, l, c, ATR_PERIOD)
    a_pct = [x / y if x is not None else None for x, y in zip(a, c)]
    return dict(
        date=[b["date"] for b in bars], o=o, h=h, l=l, c=c,
        ema20=ind.ema(c, 20), ema50=ind.ema(c, 50), ema200=ind.ema(c, 200),
        rsi=ind.rsi(c, 14), macd=line, macd_sig=sig, hist=hist,
        atr=a, atr_pct=a_pct, atr_med=ind.rolling_median(a_pct, VOL_MEDIAN_DAYS),
        hh20=ind.rolling(h, 20, max, shift=1), ll20=ind.rolling(l, 20, min, shift=1),
    )


def signal_at(f, i):
    """Сигнал за закритою свічкою i, або None, якщо бракує історії."""
    if i < WARMUP:
        return None
    c, e20, e50, e200 = f["c"][i], f["ema20"][i], f["ema50"][i], f["ema200"][i]
    a, r, hist, hist3 = f["atr"][i], f["rsi"][i], f["hist"][i], f["hist"][i - 3]
    if None in (e200, a, r, hist, hist3, f["atr_med"][i], f["hh20"][i]):
        return None
    side = 1 if c > e200 else -1 if c < e200 else 0
    snap = dict(close=c, ema20=e20, ema50=e50, ema200=e200, rsi=round(r, 1), macd_hist=hist,
                atr=a, atr_pct=f["atr_pct"][i], atr_med90=f["atr_med"][i])
    if side == 0:
        return dict(direction="NONE", strength=0, reasons=[], **snap)

    score, why = 2, ["ціна вище EMA200" if side > 0 else "ціна нижче EMA200"]
    if side * (e50 - e200) > 0:
        score += 1; why.append("EMA50 за трендом")
    if side * (e20 - e50) > 0:
        score += 1; why.append("EMA20 за трендом")
    if side * (f["macd"][i] - f["macd_sig"][i]) > 0:
        score += 1; why.append("MACD за трендом")
    if side * (hist - hist3) > 0:
        score += 1; why.append("імпульс MACD росте")
    rf = r if side > 0 else 100 - r
    if 45 <= rf <= 68:
        score += 2; why.append(f"RSI {r:.0f} у робочій зоні")
    elif rf > 75:
        score -= 2; why.append(f"RSI {r:.0f} — перегрів")
    ext = side * (c - e20) / a
    if ext > 3:
        score -= 2; why.append(f"ціна за {ext:.1f} ATR від EMA20 — наздоганяння")
    elif 0 <= ext <= 1:
        score += 1; why.append("вхід на відкаті до EMA20")
    if (side > 0 and c > f["hh20"][i]) or (side < 0 and c < f["ll20"][i]):
        score += 1; why.append("пробій 20-денного діапазону")

    return dict(direction="LONG" if side > 0 else "SHORT", strength=max(0, min(10, score)),
                stop_dist=STOP_ATR * a, reasons=why, **snap)


def signals(bars):
    """{date: сигнал} для всієї історії активу — рахується один раз."""
    f = prepare(bars)
    out = {}
    for i in range(len(bars)):
        s = signal_at(f, i)
        if s and s["direction"] != "NONE":
            out[f["date"][i]] = s
    return out
