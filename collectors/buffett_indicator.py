"""Buffett Indicator: Wilshire 5000 total market cap vs US GDP.

Wilshire 5000 (^W5000) approximates total US market cap in billions; the index
level is treated as a direct proxy (1 index point ≈ $1 billion market cap, per
the original Wilshire definition).  GDP comes from the FRED API (series "GDP",
billions of dollars, annualised quarterly).

Ratio = (Wilshire index level / GDP in billions) * 100

Classification (fixed thresholds, used only as a fallback):
  < 80   → Undervalued
  80-100 → Fair Value
  100-140→ Overvalued
  > 140  → Extreme

Primary classification is the percentile of today's ratio in the
recorded history (logs/buffett_history.json), because the fixed 140%
cut has been permanently triggered since 2021 (ratio 218-240% in
May-Dec 2026 alone) and no longer discriminates:
  percentile < 25 → Undervalued
  percentile < 50 → Fair Value
  percentile < 75 → Overvalued
  percentile < 90 → High
  percentile >=90 → Extreme
Percentile is used once at least 30 daily values are recorded.

Requires FRED_API_KEY in the environment (free key at fred.stlouisfed.org).
Fetched once per run, not per ticker.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path


import requests
import yfinance as yf

logger = logging.getLogger(__name__)

HISTORY_FILE = Path(__file__).resolve().parents[1] / "logs" / "buffett_history.json"
MIN_HISTORY_DAYS = 30  # need this many recorded days before percentile is used


def _load_history() -> dict:
    try:
        return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_history(history: dict) -> None:
    try:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        HISTORY_FILE.write_text(json.dumps(history, indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning(f"Buffett Indicator: could not save history: {e}")


def _percentile(values: list[float], x: float) -> float:
    if not values:
        return 0.0
    return sum(1 for v in values if v <= x) / len(values) * 100.0


def _classify_by_percentile(pct: float) -> str:
    if pct < 25:
        return "Undervalued"
    if pct < 50:
        return "Fair Value"
    if pct < 75:
        return "Overvalued"
    if pct < 90:
        return "High"
    return "Extreme"


FRED_URL = (
    "https://api.stlouisfed.org/fred/series/observations"
    "?series_id=GDP&file_type=json&sort_order=desc&limit=1&api_key={key}"
)
TIMEOUT = 10


def _classify(ratio_pct: float) -> str:
    if ratio_pct < 80:
        return "Undervalued"
    if ratio_pct < 100:
        return "Fair Value"
    if ratio_pct < 140:
        return "Overvalued"
    return "Extreme"


def fetch_buffett_indicator() -> dict | None:
    """Compute Buffett Indicator from live Wilshire 5000 and FRED GDP.

    Returns:
        {
            "wilshire":       float,   # index level (proxy for market cap $B)
            "gdp_billions":   float,   # annualised GDP in billions
            "ratio_pct":      float,   # (wilshire / gdp_billions) * 100
            "classification": str,
        }
    or None on any failure (missing key, network error, bad parse).
    """
    api_key = os.getenv("FRED_API_KEY", "").strip()
    if not api_key:
        logger.warning("FRED_API_KEY not set; Buffett Indicator unavailable")
        return None

    # --- Wilshire 5000 ---
    try:
        hist = yf.Ticker("^W5000").history(period="5d")
    except Exception as e:
        logger.warning(f"Buffett Indicator: Wilshire 5000 fetch failed: {e}")
        return None

    if hist.empty:
        logger.warning("Buffett Indicator: ^W5000 returned empty history")
        return None

    wilshire = float(hist["Close"].iloc[-1])

    # --- FRED GDP ---
    try:
        resp = requests.get(FRED_URL.format(key=api_key), timeout=TIMEOUT)
        resp.raise_for_status()
        payload = resp.json()
        observations = payload.get("observations") or []
        if not observations:
            logger.warning("Buffett Indicator: FRED returned no GDP observations")
            return None
        gdp_billions = float(observations[0]["value"])
    except Exception as e:
        logger.warning(f"Buffett Indicator: FRED GDP fetch failed: {e}")
        return None

    if gdp_billions <= 0:
        logger.warning("Buffett Indicator: GDP value is non-positive; skipping")
        return None

    ratio_pct = (wilshire / gdp_billions) * 100

    # Record today's value and classify by percentile when history allows.
    import datetime
    history = _load_history()
    history[datetime.date.today().isoformat()] = round(ratio_pct, 1)
    _save_history(history)
    values = sorted(history.values())
    percentile = _percentile(values, ratio_pct) if len(values) >= MIN_HISTORY_DAYS else None
    classification = (
        _classify_by_percentile(percentile) if percentile is not None
        else _classify(ratio_pct)
    )

    return {
        "wilshire":       round(wilshire, 0),
        "gdp_billions":   round(gdp_billions, 0),
        "ratio_pct":      round(ratio_pct, 1),
        "percentile":     round(percentile, 1) if percentile is not None else None,
        "classification": classification,
    }


def format_summary(data: dict | None) -> str:
    """One-line summary for the macro context header."""
    if data is None:
        return "Buffett Indicator: unavailable"
    pct = data.get("percentile")
    pct_txt = f" (percentile {pct:.0f})" if pct is not None else ""
    return (
        f"Buffett Indicator: {data['ratio_pct']:.0f}% — {data['classification']}{pct_txt} "
        f"(historical avg ~120%)"
    )
