"""
Support and Resistance Bounce Detector Tests

This module validates the SupportResistanceBounceDetector and SetupValidator
using synthetic candle data to simulate clean support/resistance touches and bounces.
"""

import pytest
import pandas as pd
import numpy as np
from datetime import datetime, timedelta, timezone
from forex_copilot.config import settings
from forex_copilot.detectors.base import Setup, SetupValidator
from forex_copilot.detectors.support_resistance import SupportResistanceBounceDetector


def create_base_df(price: float, count: int = 100, tf_mins: int = 15) -> pd.DataFrame:
    """
    Generates a basic flat technical analysis dataframe of candles.
    """
    times = [datetime.now(timezone.utc) - timedelta(minutes=i * tf_mins) for i in range(count)]
    times.reverse()
    
    df = pd.DataFrame({
        "time": times,
        "open": [price] * count,
        "high": [price + 0.0005] * count,
        "low": [price - 0.0005] * count,
        "close": [price] * count,
        "tick_volume": [100] * count,
        "spread": [10] * count  # 10 points = 1.0 pip
    })
    return df


def test_buy_bounce_setup():
    """
    Tests that a clear support level touched 3 times and bounced yields a BUY setup.
    """
    # Base level around 1.0800
    df_h4 = create_base_df(1.0830, 100, 240)
    df_h1 = create_base_df(1.0830, 100, 60)
    df_m15 = create_base_df(1.0830, 100, 15)

    # Inject three clean swing lows in H1/H4 at exactly 1.0800
    # To make them swing lows, they must be lower than their neighbors (range 5)
    for df in [df_h1, df_h4]:
        df.loc[20, "low"] = 1.0800
        df.loc[20, "high"] = 1.0810
        df.loc[20, "close"] = 1.0805
        
        df.loc[50, "low"] = 1.0800
        df.loc[50, "high"] = 1.0810
        df.loc[50, "close"] = 1.0805
        
        df.loc[80, "low"] = 1.0800
        df.loc[80, "high"] = 1.0810
        df.loc[80, "close"] = 1.0805

    # Configure M15 trigger candles
    # ATR will be roughly 0.0010
    # Latest candle (index 99) closes at 1.0810, open 1.0802, low 1.0802 (approaching support 1.0800)
    df_m15.loc[99, "open"] = 1.0802
    df_m15.loc[99, "low"] = 1.0801
    df_m15.loc[99, "high"] = 1.0812
    df_m15.loc[99, "close"] = 1.0810

    detector = SupportResistanceBounceDetector(min_touches=3)
    candles = {"M15": df_m15, "H1": df_h1, "H4": df_h4}
    
    setup = detector.scan("EURUSD", candles)
    assert setup is not None
    assert setup.side == "buy"
    assert setup.entry == 1.0810
    assert setup.stop_loss < 1.0800  # SL should be below support level


def test_sell_bounce_setup():
    """
    Tests that a clear resistance level touched 3 times and bounced yields a SELL setup.
    """
    df_h4 = create_base_df(1.0800, 100, 240)
    df_h1 = create_base_df(1.0800, 100, 60)
    df_m15 = create_base_df(1.0800, 100, 15)

    # Inject three swing highs in H1/H4 at exactly 1.0900
    for df in [df_h1, df_h4]:
        df.loc[20, "high"] = 1.0900
        df.loc[20, "low"] = 1.0890
        df.loc[20, "close"] = 1.0895
        
        df.loc[50, "high"] = 1.0900
        df.loc[50, "low"] = 1.0890
        df.loc[50, "close"] = 1.0895
        
        df.loc[80, "high"] = 1.0900
        df.loc[80, "low"] = 1.0890
        df.loc[80, "close"] = 1.0895

    # Configure M15 trigger candles
    # Price approaches resistance 1.0900 and closes down at 1.0890 (bearish)
    df_m15.loc[99, "open"] = 1.0898
    df_m15.loc[99, "high"] = 1.0899
    df_m15.loc[99, "low"] = 1.0888
    df_m15.loc[99, "close"] = 1.0890

    detector = SupportResistanceBounceDetector(min_touches=3)
    candles = {"M15": df_m15, "H1": df_h1, "H4": df_h4}
    
    setup = detector.scan("EURUSD", candles)
    assert setup is not None
    assert setup.side == "sell"
    assert setup.entry == 1.0890
    assert setup.stop_loss > 1.0900  # SL should be above resistance level


def test_validator_reject_bad_rr():
    """
    Verifies that SetupValidator rejects setups with R:R below the threshold.
    """
    # Buy setup: Entry 1.0810, SL 1.0790 (20 pips risk).
    # TP 1.0830 -> R:R is 1.0 (rejections expected if MIN_RR_RATIO is 1.5)
    setup = Setup(
        symbol="EURUSD",
        side="buy",
        entry=1.0810,
        stop_loss=1.0790,
        take_profit=1.0830,
        timeframe="M15",
        detector_name="support_resistance",
        raw_score=80.0
    )
    
    # 1.0 pip spread
    valid, reason = SetupValidator(setup, spread_pips=1.0)
    assert valid is False
    assert "Risk-to-Reward ratio" in reason


def test_validator_reject_tight_sl_vs_spread():
    """
    Verifies that setups with stop loss too close to entry (relative to spread) are rejected.
    """
    # Risk distance: 1.0810 - 1.0808 = 0.0002 (2 pips)
    # Spread is 1.5 pips. 2x spread = 3 pips. Setup should be blocked.
    setup = Setup(
        symbol="EURUSD",
        side="buy",
        entry=1.0810,
        stop_loss=1.0808,
        take_profit=1.0860,
        timeframe="M15",
        detector_name="support_resistance",
        raw_score=80.0
    )
    
    valid, reason = SetupValidator(setup, spread_pips=1.5)
    assert valid is False
    assert "too tight" in reason


def test_validator_sanity_checks():
    """
    Verifies direction rules check bounds (wrong side SL or TP).
    """
    # Buy: SL above entry (wrong side)
    setup_bad_sl = Setup(
        symbol="EURUSD",
        side="buy",
        entry=1.0810,
        stop_loss=1.0820,
        take_profit=1.0860,
        timeframe="M15",
        detector_name="support_resistance",
        raw_score=80.0
    )
    valid, reason = SetupValidator(setup_bad_sl, spread_pips=1.0)
    assert valid is False
    assert "Stop Loss must be BELOW" in reason

    # Sell: TP above entry (wrong side)
    setup_bad_tp = Setup(
        symbol="EURUSD",
        side="sell",
        entry=1.0810,
        stop_loss=1.0830,
        take_profit=1.0840,
        timeframe="M15",
        detector_name="support_resistance",
        raw_score=80.0
    )
    valid, reason = SetupValidator(setup_bad_tp, spread_pips=1.0)
    assert valid is False
    assert "Take Profit must be BELOW" in reason
