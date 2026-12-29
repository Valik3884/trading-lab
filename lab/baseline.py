"""Базова математична модель v2: один розрахунок на актив на день, спільний для 3 стратегій.

Сигнал рахується за ЗАКРИТОЮ денною свічкою i, вхід — на відкритті наступної.

КРИПТА — «тренд» (LONG і SHORT):
  умова   закриття вище максимуму попередніх N днів І вище EMA200 (SHORT — дзеркально) .. 2
  сила    EMA50 за трендом EMA200 ............................................ 2
          90-денна зміна ціни за трендом ...................................... 2
          сильне закриття (у верхній чверті свічки) ........................... 1
          об'єм вище середнього за 20 днів .................................... 1
          не перегріто: ціна ≤ 2.5 ATR від EMA20 .............................. 1
          спокійна волатильність: ATR% ≤ 1.2 × медіани 90 днів ................ 1
  вихід   рухомий стоп: найкраще закриття з моменту входу − k × ATR; цілі немає.

АКЦІЇ — «купівля відкату» (лише LONG):
  умова   закриття вище SMA200 І RSI(2) < поріг
  сила    глибина провалу: RSI(2) < 5 → 3, інакше 2
          SMA50 вище SMA200 ................................................... 2
          ціна більш ніж на 5% вище SMA200 (сильний тренд) .................... 2
          3+ дні падіння поспіль .............................................. 1
          падіння за 5 днів ≥ 1.5 ATR ......................................... 1
          без паніки: ATR% ≤ 1.5 × медіани 90 днів ............................ 1
  вихід   закриття вище SMA5 → продаж на наступному відкритті; аварійний стоп k × ATR.
"""
from . import indicators as ind
from .config import ATR_PERIOD, MODELS, VOL_MEDIAN_DAYS

VERSION = "v2-2026-12-29"
WARMUP = 210


def prepare(bars):
    o = [b["o"] for b in bars]
    h = [b["h"] for b in bars]
    l = [b["l"] for b in bars]
    c = [b["c"] for b in bars]
    v = [b["v"] for b in bars]
    a = ind.atr(h, l, c, ATR_PERIOD)
    a_pct = [x / y if x is not None else None for x, y in zip(a, c)]
    f = dict(date=[b["date"] for b in bars], o=o, h=h, l=l, c=c, v=v,
             ema20=ind.ema(c, 20), ema50=ind.ema(c, 50), ema200=ind.ema(c, 200),
             sma5=ind.rolling(c, 5, lambda w: sum(w) / 5), sma50=ind.rolling(c, 50, lambda w: sum(w) / 50),
             sma200=ind.rolling(c, 200, lambda w: sum(w) / 200),
             rsi2=ind.rsi(c, 2), atr=a, atr_pct=a_pct, atr_med=ind.rolling_median(a_pct, VOL_MEDIAN_DAYS),
             vol20=ind.rolling(v, 20, lambda w: sum(w) / 20, shift=1),
             roc90=[c[i] / c[i - 90] - 1 if i >= 90 else None for i in range(len(c))])
    f["hh"], f["ll"] = {}, {}
    return f


def _hl(f, n):
    if n not in f["hh"]:
        f["hh"][n] = ind.rolling(f["h"], n, max, shift=1)
        f["ll"][n] = ind.rolling(f["l"], n, min, shift=1)
    return f["hh"][n], f["ll"][n]


def _snap(f, i):
    return dict(close=f["c"][i], atr=f["atr"][i], atr_pct=f["atr_pct"][i], atr_med90=f["atr_med"][i],
                rsi2=None if f["rsi2"][i] is None else round(f["rsi2"][i], 1))


def trend_signal(f, i, p):
    hh, ll = _hl(f, p["breakout"])
    need = (f["ema200"][i], f["ema50"][i], f["atr"][i], f["atr_med"][i], hh[i], f["roc90"][i], f["vol20"][i])
    if i < WARMUP or None in need:
        return None
    c, e200, a = f["c"][i], f["ema200"][i], f["atr"][i]
    if c > hh[i] and c > e200:
        side = 1
    elif c < ll[i] and c < e200:
        side = -1
    else:
        return None
    score = 2
    why = [f"пробій {p['breakout']}-денного {'максимуму' if side > 0 else 'мінімуму'} за трендом EMA200"]
    if side * (f["ema50"][i] - e200) > 0:
        score += 2; why.append("EMA50 за трендом")
    if side * f["roc90"][i] > 0:
        score += 2; why.append(f"за 90 днів {f['roc90'][i] * 100:+.0f}%")
    rng = f["h"][i] - f["l"][i]
    pos = (c - f["l"][i]) / rng if rng else 0.5
    if (side > 0 and pos >= 0.75) or (side < 0 and pos <= 0.25):
        score += 1; why.append("сильне закриття")
    if f["v"][i] > f["vol20"][i]:
        score += 1; why.append("об'єм вище середнього")
    if side * (c - f["ema20"][i]) / a <= 2.5:
        score += 1; why.append("не перегріто")
    if f["atr_pct"][i] <= 1.2 * f["atr_med"][i]:
        score += 1; why.append("спокійна волатильність")
    return dict(direction="LONG" if side > 0 else "SHORT", strength=score, model="trend",
                stop_dist=p["trail_atr"] * a, reasons=why, **_snap(f, i))


def pullback_signal(f, i, p):
    need = (f["sma200"][i], f["sma50"][i], f["rsi2"][i], f["atr"][i], f["atr_med"][i])
    if i < WARMUP or None in need:
        return None
    c, r2, a = f["c"][i], f["rsi2"][i], f["atr"][i]
    if not (c > f["sma200"][i] and r2 < p["rsi2_entry"]):
        return None
    score = 3 if r2 < 5 else 2
    why = [f"RSI(2) {r2:.1f} — короткий провал у висхідному тренді"]
    if f["sma50"][i] > f["sma200"][i]:
        score += 2; why.append("SMA50 вище SMA200")
    if c > 1.05 * f["sma200"][i]:
        score += 2; why.append("ціна >5% над SMA200")
    if all(f["c"][i - k] < f["c"][i - k - 1] for k in range(3)):
        score += 1; why.append("3+ дні падіння поспіль")
    if f["c"][i - 5] - c >= 1.5 * a:
        score += 1; why.append("різке падіння за 5 днів")
    if f["atr_pct"][i] <= 1.5 * f["atr_med"][i]:
        score += 1; why.append("без паніки")
    return dict(direction="LONG", strength=score, model="pullback",
                stop_dist=p["stop_atr"] * a, reasons=why, **_snap(f, i))


def signals(bars, kind, params=None):
    """(f, {date: сигнал}) — фічі потрібні бектесту для рухомого стопу і виходу на відскоку."""
    p = params or MODELS[kind]
    f = prepare(bars)
    fn = trend_signal if p["model"] == "trend" else pullback_signal
    out = {}
    for i in range(len(bars)):
        s = fn(f, i, p)
        if s:
            out[f["date"][i]] = s
    return f, out
