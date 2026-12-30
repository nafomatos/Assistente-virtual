"""Tests for the NaN current-price guard (2026-12-30).

Real-data context: yfinance returned a partial last row for XRX
(2026-12-30 report) and ASTS (2026-12-22 report) — Volume present,
Close = NaN. current_price became NaN, and because comparisons
against NaN are all False, no downstream gate stopped the ticker;
anomalous volume alone solo-triggered AMBER with $nan / RSI nan /
z-score nan in the published report.

Fix: collectors/market_data.py raises ValueError on a NaN /
non-positive / non-finite current price (caller skips the ticker
for the day), and output/document_builder.is_null_data() treats a
missing/invalid current_price as null data (defense in depth for
cached or legacy signal dicts).
"""

from __future__ import annotations

import math

import pytest

from output.document_builder import get_alert_tier, is_null_data


def _signals(price=100.0, vol_ratio=2.8, vol_class="anomalous") -> dict:
    """XRX-shaped signals: anomalous volume, everything else quiet."""
    return {
        "market": {
            "current_price": price,
            "daily_return_pct": float("nan"),
            "recent_news": [],
            "long_horizon": {"price_extension_200d": None},
        },
        "volume": {
            "classification": vol_class,
            "ratio": vol_ratio,
            "data_quality": "ok",
        },
        "velocity": {
            "classification": "normal",
            "z_score_30d": float("nan"),
            "z_score_200d": float("nan"),
            "direction": "up",
            "macro_extreme": False,
        },
        "rsi": {"rsi": float("nan"), "classification": "normal"},
        "sentiment": None,
    }


@pytest.mark.parametrize(
    "bad_price",
    [float("nan"), None, 0, 0.0, -1.5, float("inf"), float("-inf")],
)
def test_invalid_price_is_null_data_and_never_alerts(bad_price):
    s = _signals(price=bad_price)
    assert is_null_data(s) is True
    assert get_alert_tier(s) is None


def test_extreme_volume_with_nan_price_never_alerts():
    s = _signals(price=float("nan"), vol_ratio=43.0, vol_class="extreme")
    assert get_alert_tier(s) is None


def test_missing_market_dict_never_alerts():
    s = _signals()
    del s["market"]
    assert is_null_data(s) is True
    assert get_alert_tier(s) is None


def test_valid_price_anomalous_volume_still_amber():
    """The guard must not swallow real signals: valid price +
    anomalous volume (the XRX volume reading) still tiers AMBER."""
    s = _signals(price=1.77)
    assert is_null_data(s) is False
    assert get_alert_tier(s) == "amber"


def test_nan_price_is_not_finite_sanity():
    # Documents the root cause: NaN comparisons are all False, so
    # threshold gates alone can never reject a NaN price.
    assert not (float("nan") > 0)
    assert not math.isfinite(float("nan"))
