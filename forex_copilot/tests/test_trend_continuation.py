"""
Trend Continuation Pullback Detector Tests
"""

import pytest
import pandas as pd
import numpy as np
from datetime import datetime, timedelta, timezone
from forex_copilot.detectors.trend_continuation import TrendContinuationDetector


def create_trending_df(start_price: float, slope: float, count: int = 100, tf_mins: int = 15) -> pd.DataFrame:
    """
    Generates a trending technical analysis dataframe.
    """
    times = [datetime.now(timezone.utc) - timedelta(minutes=i * tf_mins) for i in range(count)]
    times.reverse()
    
    prices = [start_price + (i * slope) for i in range(count)]
    
    df = pd.DataFrame({
        "time": times,
        "open": [p - 0.0002 for p in prices],
        "high": [p + 0.0005 for p in prices],
        "low": [p - 0.0005 for p in prices],
        "close": prices,
        "tick_volume": [100] * count,
        "spread": [10] * count
    })
    return df


def test_trend_continuation_fires_on_uptrend_pullback():
    """
    Tests that a clear uptrend followed by a pullback to EMA(20) on M15
    and a continuation signal generates a BUY setup.
    """
    # Create trending H1 and H4: prices increasing by 0.0005 per candle to make slope strongly positive
    df_h4 = create_trending_df(1.0500, 0.0005, 100, 240)
    df_h1 = create_trending_df(1.0500, 0.0005, 100, 60)
    
    # Create trending M15 up to candle 97
    df_m15 = create_trending_df(1.0700, 0.0002, 100, 15)
    
    # Let's calculate what EMA(20) will be roughly at the end of df_m15.
    # It will be close to 1.0890 (start 1.0700 + 95 * 0.0002 = 1.0890).
    # Let's inject a pullback on M15:
    # Candle 98: Pullback touches/goes below EMA(20). Let's force it down.
    # EMA(20) at index 98 is around 1.0890.
    df_m15.loc[98, "open"] = 1.0895
    df_m15.loc[98, "low"] = 1.0850 # Touched below EMA
    df_m15.loc[98, "high"] = 1.0900
    df_m15.loc[98, "close"] = 1.0870
    
    # Candle 99: Closes back above EMA(20) (say EMA20 is 1.0890), bullish, close in top third of range
    # Let's set EMA20 to roughly 1.0890, so close at 1.0910, open at 1.0860, low at 1.0855, high at 1.0915
    # range = 1.0915 - 1.0855 = 0.0060. top third threshold = 1.0915 - 0.0020 = 1.0895. Close of 1.0910 is in top third.
    df_m15.loc[99, "open"] = 1.0870
    df_m15.loc[99, "low"] = 1.0860
    df_m15.loc[99, "high"] = 1.0915
    df_m15.loc[99, "close"] = 1.0910
    
    detector = TrendContinuationDetector()
    candles = {"M15": df_m15, "H1": df_h1, "H4": df_h4}
    
    setup = detector.scan("EURUSD", candles)
    assert setup is not None
    assert setup.side == "buy"
    assert setup.entry == 1.0910
    assert setup.stop_loss < 1.0910


def test_trend_continuation_does_not_fire_when_flat():
    """
    Tests that if the EMAs/prices are flat (no trend), the detector does NOT fire.
    """
    # Create flat data
    df_h4 = create_trending_df(1.0800, 0.0, 100, 240)
    df_h1 = create_trending_df(1.0800, 0.0, 100, 60)
    df_m15 = create_trending_df(1.0800, 0.0, 100, 15)
    
    detector = TrendContinuationDetector()
    candles = {"M15": df_m15, "H1": df_h1, "H4": df_h4}
    
    setup = detector.scan("EURUSD", candles)
    assert setup is None
