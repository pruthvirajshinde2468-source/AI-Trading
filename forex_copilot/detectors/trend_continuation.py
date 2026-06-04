"""
Trend Continuation Pullback Detector

This module implements the TrendContinuationDetector strategy.
It scans historical H1 and H4 candles to identify strong trends using EMA(50).
On M15, it waits for a pullback to the EMA(20), followed by a bullish/bearish continuation trigger.
"""

from typing import Optional, Tuple, List
import pandas as pd
import numpy as np
from loguru import logger
from datetime import datetime, timezone
from forex_copilot.config import settings
from forex_copilot.detectors.base import SetupDetector, Setup, get_pip_size
from forex_copilot.detectors.support_resistance import calculate_atr, calculate_rsi, get_swing_points


def calculate_ema(series: pd.Series, period: int) -> pd.Series:
    """
    Calculates the Exponential Moving Average (EMA) of a series.
    """
    return series.ewm(span=period, adjust=False).mean()


class TrendContinuationDetector(SetupDetector):
    """
    Scans H1 and H4 for trend alignment using EMA(50),
    and triggers pullback entries on M15 using EMA(20).
    """

    def __init__(self):
        super().__init__(name="trend_continuation", timeframes=["M15", "H1", "H4"])

    def _check_htf_trend(self, df: pd.DataFrame) -> str:
        """
        Identifies the trend on a timeframe using EMA(50).
        Uptrend: EMA(50) slope positive over last 20 candles AND price above EMA(50).
        Downtrend: EMA(50) slope negative over last 20 candles AND price below EMA(50).
        Returns 'uptrend', 'downtrend', or 'none'.
        """
        if len(df) < 75:
            return 'none'

        close = df['close']
        ema50 = calculate_ema(close, 50)

        # Check prices of the last 20 candles
        price_above = all(close.iloc[-i] > ema50.iloc[-i] for i in range(1, 21))
        price_below = all(close.iloc[-i] < ema50.iloc[-i] for i in range(1, 21))

        # Check slope of EMA(50) over the last 20 candles
        # Positive slope: EMA50[t] > EMA50[t-1] for all last 20 steps
        slope_positive = True
        slope_negative = True
        for i in range(1, 21):
            idx = -i
            # ema50.iloc[idx] vs ema50.iloc[idx - 1]
            if ema50.iloc[idx] <= ema50.iloc[idx - 1]:
                slope_positive = False
            if ema50.iloc[idx] >= ema50.iloc[idx - 1]:
                slope_negative = False

        if slope_positive and price_above:
            return 'uptrend'
        elif slope_negative and price_below:
            return 'downtrend'
        return 'none'

    def scan(self, symbol: str, candles_by_tf: dict[str, pd.DataFrame]) -> Optional[Setup]:
        df_m15 = candles_by_tf.get("M15")
        df_h1 = candles_by_tf.get("H1")
        df_h4 = candles_by_tf.get("H4")

        # 1. Sanity checks on inputs
        if df_m15 is None or len(df_m15) < 35:
            return None
        if df_h1 is None or len(df_h1) < 75:
            return None
        if df_h4 is None or len(df_h4) < 75:
            return None

        # 2. Identify trend on HTF (H1 and H4)
        h1_trend = self._check_htf_trend(df_h1)
        h4_trend = self._check_htf_trend(df_h4)

        # We require at least one HTF to have a trend, and no contradiction.
        # But wait, let's align: if both are 'none', we have no trend.
        # If one is uptrend and the other is none, that's okay, but let's see.
        # The prompt says: "On H1 and H4: identify trend via EMA(50) slope and price position vs EMA.
        # Uptrend: EMA(50) slope positive over last 20 candles AND price above EMA(50).
        # Downtrend: mirrored.
        # On M15: wait for pullback...
        # raw_score from: HTF alignment (H1+H4 both same direction)..."
        # So we can operate if at least H1 has a trend, or we require H1 or H4.
        # Let's say we require H1 trend to be active, and if H4 agrees, we get extra alignment score.
        # If they disagree (e.g. H1 uptrend, H4 downtrend), we return None.
        if h1_trend == 'none' and h4_trend == 'none':
            return None
        if h1_trend != 'none' and h4_trend != 'none' and h1_trend != h4_trend:
            return None

        # Dominant trend is the one from H1 (or H4 if H1 is none)
        trend = h1_trend if h1_trend != 'none' else h4_trend

        # 3. Analyze M15 EMA(20) and pullback
        close_m15 = df_m15['close']
        high_m15 = df_m15['high']
        low_m15 = df_m15['low']
        open_m15 = df_m15['open']
        ema20_m15 = calculate_ema(close_m15, 20)

        latest_idx = -1
        prev_idx = -2

        latest_close = float(close_m15.iloc[latest_idx])
        latest_open = float(open_m15.iloc[latest_idx])
        latest_low = float(low_m15.iloc[latest_idx])
        latest_high = float(high_m15.iloc[latest_idx])
        latest_ema20 = float(ema20_m15.iloc[latest_idx])

        prev_low = float(low_m15.iloc[prev_idx])
        prev_high = float(high_m15.iloc[prev_idx])
        prev_ema20 = float(ema20_m15.iloc[prev_idx])

        m15_atr = calculate_atr(df_m15, 14)
        pip_size = get_pip_size(symbol)
        spread_pips = float(df_m15.iloc[-1].get('spread', 0)) / 10.0 if 'spread' in df_m15.columns else 1.5

        # Check pullback and trigger conditions
        trigger = False
        side = ""
        pullback_low = 0.0
        pullback_high = 0.0

        if trend == 'uptrend':
            # Price touched EMA(20) (either current low or previous low was at or below EMA(20))
            touched = (latest_low <= latest_ema20) or (prev_low <= prev_ema20)
            # Closed back above it
            closed_above = latest_close > latest_ema20
            # Bullish candle
            bullish = latest_close > latest_open
            # Close in top third of candle range: (close - low) / (high - low) >= 2/3
            range_val = latest_high - latest_low
            in_top_third = False
            if range_val > 0:
                in_top_third = (latest_close - latest_low) / range_val >= (2.0 / 3.0)
            else:
                in_top_third = True

            if touched and closed_above and bullish and in_top_third:
                trigger = True
                side = "buy"
                # Pullback low is the minimum low of recent pullback candles (e.g. last 4 candles)
                pullback_low = float(low_m15.iloc[-4:].min())

        elif trend == 'downtrend':
            # Price touched EMA(20) (either current high or previous high was at or above EMA(20))
            touched = (latest_high >= latest_ema20) or (prev_high >= prev_ema20)
            # Closed back below it
            closed_below = latest_close < latest_ema20
            # Bearish candle
            bearish = latest_close < latest_open
            # Close in bottom third of candle range: (high - close) / (high - low) >= 2/3
            range_val = latest_high - latest_low
            in_bottom_third = False
            if range_val > 0:
                in_bottom_third = (latest_high - latest_close) / range_val >= (2.0 / 3.0)
            else:
                in_bottom_third = True

            if touched and closed_below and bearish and in_bottom_third:
                trigger = True
                side = "sell"
                # Pullback high is the maximum high of recent pullback candles (e.g. last 4 candles)
                pullback_high = float(high_m15.iloc[-4:].max())

        if not trigger:
            return None

        # Entry is close of continuation candle
        entry = latest_close

        # Stop Loss
        if side == "buy":
            sl = pullback_low
            # Ensure at minimum 1 * ATR away
            if entry - sl < m15_atr:
                sl = entry - m15_atr
        else:
            sl = pullback_high
            # Ensure at minimum 1 * ATR away
            if sl - entry < m15_atr:
                sl = entry + m15_atr

        stop_distance = abs(entry - sl)
        if stop_distance <= 0:
            return None

        # Take Profit: 2x stop distance OR previous swing high/low, whichever closer
        tp = None
        # Let's get swing points on M15
        m15_swings = get_swing_points(df_m15)
        if side == "buy":
            # Previous swing high (resistance) closer than 2x stop distance
            high_swings = [s[0] for s in m15_swings if s[1] == 'resistance' and s[0] > entry]
            candidate_tp = min(high_swings) if high_swings else None
            default_tp = entry + 2.0 * stop_distance
            if candidate_tp is not None and candidate_tp < default_tp:
                tp = candidate_tp
            else:
                tp = default_tp
        else:
            # Previous swing low (support) closer than 2x stop distance
            low_swings = [s[0] for s in m15_swings if s[1] == 'support' and s[0] < entry]
            candidate_tp = max(low_swings) if low_swings else None
            default_tp = entry - 2.0 * stop_distance
            if candidate_tp is not None and candidate_tp > default_tp:
                tp = candidate_tp
            else:
                tp = default_tp

        # Calculate raw score (max 100)
        score = 40.0 # Base score for having a valid signal

        # 1. Trend strength (EMA slope steepness on H1)
        h1_ema50 = calculate_ema(df_h1['close'], 50)
        # Calculate slope: percentage change over last 20 candles
        slope_pct = abs(h1_ema50.iloc[-1] - h1_ema50.iloc[-20]) / h1_ema50.iloc[-20] * 100.0
        # Normalize: slope_pct of 0.05% or more is very steep. Let's add up to 20 points
        score += min(20.0, slope_pct * 300.0)

        # 2. HTF alignment (H1 + H4 same direction = +20)
        if h1_trend == h4_trend and h1_trend != 'none':
            score += 20.0

        # 3. Pullback depth (38%-62% Fibonacci of recent leg = ideal (+20), outside = +5)
        # To find recent leg: find swing low/high prior to the pullback in last 30 candles
        recent_m15 = df_m15.iloc[-30:]
        if side == "buy":
            leg_low = float(recent_m15['low'].min())
            leg_high = float(recent_m15['high'].max())
            leg_range = leg_high - leg_low
            if leg_range > 0:
                # pullback depth: percentage of range retraced from high to latest low
                depth = (leg_high - latest_low) / leg_range
                if 0.38 <= depth <= 0.62:
                    score += 20.0
                else:
                    score += 5.0
            else:
                score += 5.0
        else:
            leg_low = float(recent_m15['low'].min())
            leg_high = float(recent_m15['high'].max())
            leg_range = leg_high - leg_low
            if leg_range > 0:
                depth = (latest_high - leg_low) / leg_range
                if 0.38 <= depth <= 0.62:
                    score += 20.0
                else:
                    score += 5.0
            else:
                score += 5.0

        # 4. Session (+10 or +15)
        timestamp_utc = df_m15['time'].iloc[-1].to_pydatetime().replace(tzinfo=timezone.utc)
        hour = timestamp_utc.hour
        session_name = "Dead Hours"
        if 13 <= hour < 17:
            score += 15
            session_name = "London/NY Overlap"
        elif 8 <= hour < 13:
            score += 10
            session_name = "London Session"
        else:
            session_name = "Quiet Hours"

        # 5. Spread filter (tight spread = +15)
        if spread_pips <= 2.0:
            score += 15.0

        score = min(100.0, max(0.0, score))

        # Populate features
        features = {
            "h1_trend": h1_trend,
            "h4_trend": h4_trend,
            "session": session_name,
            "spread_pips": round(spread_pips, 1),
            "atr_pips": round(m15_atr / pip_size, 1),
            "ema50_slope_pct": round(slope_pct, 4)
        }

        reason = (
            f"Trend Continuation {side.upper()} setup detected. HTF trend: H1={h1_trend.upper()}, H4={h4_trend.upper()}. "
            f"Price pulled back to M15 EMA(20) and closed with a strong continuation candle in {session_name}."
        )

        setup = Setup(
            symbol=symbol,
            side=side,
            entry=entry,
            stop_loss=sl,
            take_profit=tp,
            timeframe="M15",
            detector_name="trend_continuation",
            raw_score=float(score),
            features=features,
            reasoning=reason
        )

        return setup
