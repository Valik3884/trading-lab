"""Індикатори на чистому Python (списки float). None — поки бракує історії."""
from statistics import median


def ema(x, n):
    out, k, e = [None] * len(x), 2 / (n + 1), None
    for i, v in enumerate(x):
        if i == n - 1:
            e = sum(x[:n]) / n
        elif i >= n:
            e = v * k + e * (1 - k)
        out[i] = e
    return out


def rsi(c, n=14):
    out = [None] * len(c)
    if len(c) <= n:
        return out
    gains = [max(c[i] - c[i - 1], 0) for i in range(1, n + 1)]
    losses = [max(c[i - 1] - c[i], 0) for i in range(1, n + 1)]
    ag, al = sum(gains) / n, sum(losses) / n
    for i in range(n, len(c)):
        if i > n:
            ch = c[i] - c[i - 1]
            ag = (ag * (n - 1) + max(ch, 0)) / n
            al = (al * (n - 1) + max(-ch, 0)) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def macd(c, fast=12, slow=26, sig=9):
    ef, es = ema(c, fast), ema(c, slow)
    line = [a - b if a is not None and b is not None else None for a, b in zip(ef, es)]
    first = next(i for i, v in enumerate(line) if v is not None)
    s = [None] * first + ema(line[first:], sig)
    hist = [a - b if a is not None and b is not None else None for a, b in zip(line, s)]
    return line, s, hist


def atr(h, l, c, n=14):
    tr = [h[0] - l[0]] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))]
    out, a = [None] * len(c), None
    for i in range(len(c)):
        if i == n - 1:
            a = sum(tr[:n]) / n
        elif i >= n:
            a = (a * (n - 1) + tr[i]) / n
        out[i] = a
    return out


def rolling(x, n, fn, shift=0):
    """fn над вікном x[i-n-shift+1 .. i-shift]; shift=1 — без поточного бару."""
    out = [None] * len(x)
    for i in range(n + shift - 1, len(x)):
        w = x[i - n - shift + 1: i - shift + 1]
        if None not in w:
            out[i] = fn(w)
    return out


def rolling_median(x, n):
    return rolling(x, n, median)
