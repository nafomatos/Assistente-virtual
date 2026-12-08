"""Equity Fear & Greed proxy: VIX + SPY vs its 125-day average.

Replaces the previous macro source (alternative.me), which is the
Crypto Fear & Greed Index (Bitcoin-based), not an equity index. Using
it in equity gates capped bubble shorts whenever crypto panicked,
even when stocks were calm.

Same interface as the old collector so callers do not change:
    fetch_fear_greed() -> {"score", "label", "previous_score", "direction"}
    or None on failure (the pipeline degrades gracefully).

Score 0-100, same labels as before:
    0-24 Extreme Fear, 25-46 Fear, 47-54 Neutral, 55-75 Greed, 76-100 Extreme Greed

Components (equal weight):
  - VIX: 12 -> 80, 20 -> 50, 30 -> 20, 40 -> 0 (linear between points).
  - SPY vs 125-day SMA: score = clamp(50 + extension_pct * 2, 0, 100),
    so +10% above the average scores 70 and -10% scores 30.
"""

from __future__ import annotations

import logging

import yfinance as yf

logger = logging.getLogger(__name__)

_VIX_POINTS = [(10.0, 95.0), (12.0, 80.0), (20.0, 50.0), (30.0, 20.0), (40.0, 0.0)]
_LOOKBACK_DAYS = 130  # 125-day SMA + a few days of buffer


def _vix_score(vix: float) -> float:
    if vix <= _VIX_POINTS[0][0]:
        return _VIX_POINTS[0][1]
    for (x0, y0), (x1, y1) in zip(_VIX_POINTS, _VIX_POINTS[1:]):
        if x0 <= vix <= x1:
            return y0 + (y1 - y0) * (vix - x0) / (x1 - x0)
    return 0.0


def _spy_score(close: float, sma125: float) -> float:
    if not sma125:
        return 50.0
    extension_pct = (close - sma125) / sma125 * 100.0
    return max(0.0, min(100.0, 50.0 + extension_pct * 2.0))


def _label(score: int) -> str:
    if score <= 24:
        return "Extreme Fear"
    if score <= 46:
        return "Fear"
    if score <= 54:
        return "Neutral"
    if score <= 75:
        return "Greed"
    return "Extreme Greed"


def _day_score(vix: float, closes: list[float]) -> int | None:
    """Score for one day given the VIX close and SPY closes ending that day."""
    if len(closes) < 125 or vix is None:
        return None
    sma125 = sum(closes[-125:]) / 125.0
    return round((_vix_score(vix) + _spy_score(closes[-1], sma125)) / 2.0)


def fetch_fear_greed() -> dict | None:
    """Return today's equity Fear & Greed score plus direction vs yesterday."""
    try:
        vix_hist = yf.Ticker("^VIX").history(period=f"{_LOOKBACK_DAYS}d")
        spy_hist = yf.Ticker("SPY").history(period=f"{_LOOKBACK_DAYS}d")
    except Exception as e:
        logger.warning(f"equity fear & greed fetch failed: {e}")
        return None

    if vix_hist.empty or spy_hist.empty:
        logger.warning("equity fear & greed: empty history")
        return None

    vix_closes = [float(v) for v in vix_hist["Close"]]
    spy_closes = [float(v) for v in spy_hist["Close"]]
    score = _day_score(vix_closes[-1], spy_closes)
    prev_score = _day_score(vix_closes[-2], spy_closes[:-1])
    if score is None:
        logger.warning("equity fear & greed: not enough history for 125d SMA")
        return None

    if prev_score is None:
        direction = "flat"
    elif score > prev_score:
        direction = "improving"
    elif score < prev_score:
        direction = "deteriorating"
    else:
        direction = "flat"

    return {
        "score": score,
        "label": _label(score),
        "previous_score": prev_score,
        "direction": direction,
    }


def format_summary(fg: dict | None) -> str:
    """One-line summary for the report header."""
    if fg is None:
        return "Fear & Greed: unavailable"

    delta = ""
    if fg["previous_score"] is not None:
        diff = fg["score"] - fg["previous_score"]
        sign = "+" if diff > 0 else ""
        delta = f" ({sign}{diff} vs yesterday, {fg['direction']})"
    return f"Fear & Greed: {fg['score']}/100 — {fg['label']}{delta}"
