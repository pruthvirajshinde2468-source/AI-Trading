"""
Support and Resistance Bounce Detector

This module implements the SupportResistanceBounceDetector strategy.
It scans historical H1 and H4 candles to locate swing highs and lows, clusters
them into horizontal support/resistance zones, and monitors the M15 timeframe
to detect bounces.

Why we use H1/H4 for zones and M15 for triggers:
Higher timeframes (H1, H4) represent institutional key levels (market memory) where major
capital enters. Triggers on lower timeframes (M15) allow for tighter stop losses and
higher risk-to-reward ratios.
"""

from typing import Optional, Tuple, List
import pandas as pd
from loguru import logger
from datetime import datetime, timezone
from forex_copilot.config import settings
from forex_copilot.detectors.base import SetupDetector, Setup, get_pip_size


def calculate_atr(df: pd.DataFrame, period: int = 14) -> float:
    """
    Calculates the Average True Range (ATR) over a rolling period.
    TR = max(High - Low, |High - PrevClose|, |Low - PrevClose|)
    """
    if len(df) < period + 1:
        # Failsafe fallback
        return 0.0020

    high = df['high']
    low = df['low']
    close = df['close']

    tr = pd.Series(0.0, index=df.index)
    for i in range(1, len(df)):
        h = high.iloc[i]
        l = low.iloc[i]
        pc = close.iloc[i - 1]
        tr.iloc[i] = max(h - l, abs(h - pc), abs(l - pc))

    atr = tr.rolling(window=period).mean()
    return float(atr.iloc[-1])


def calculate_rsi(df: pd.DataFrame, period: int = 14) -> float:
    """
    Calculates the Relative Strength Index (RSI) for the latest candle.
    """
    if len(df) < period + 1:
        return 50.0

    close = df['close']
    delta = close.diff()

    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)

    avg_gain = gain.rolling(window=period).mean()
    avg_loss = loss.rolling(window=period).mean()

    last_gain = avg_gain.iloc[-1]
    last_loss = avg_loss.iloc[-1]

    if last_loss == 0:
        return 100.0 if last_gain > 0 else 50.0

    rs = last_gain / last_loss
    return float(100.0 - (100.0 / (1.0 + rs)))


def get_swing_points(df: pd.DataFrame) -> List[Tuple[float, str]]:
    """
    Finds swing highs and lows in the last 100 candles.
    A swing high is higher than the 5 candles before and after it.
    A swing low is lower than the 5 candles before and after it.
    """
    sub_df = df.iloc[-100:] if len(df) >= 100 else df
    highs = sub_df['high'].values
    lows = sub_df['low'].values
    n = len(sub_df)

    swing_points = []
    for i in range(5, n - 5):
        # Check swing high
        is_high = True
        for j in range(i - 5, i + 6):
            if j == i:
                continue
            if highs[i] <= highs[j]:
                is_high = False
                break

        # Check swing low
        is_low = True
        for j in range(i - 5, i + 6):
            if j == i:
                continue
            if lows[i] >= lows[j]:
                is_low = False
                break

        if is_high:
            swing_points.append((float(highs[i]), 'resistance'))
        if is_low:
            swing_points.append((float(lows[i]), 'support'))

    return swing_points


def cluster_zones(swing_points: List[Tuple[float, str]], atr: float) -> List[dict]:
    """
    Clusters swing points into horizontal S/R zones.
    Zones are grouped if prices are within 0.2 * ATR.
    """
    if not swing_points:
        return []

    # Sort swing points by price
    sorted_points = sorted(swing_points, key=lambda x: x[0])
    threshold = 0.2 * atr

    clusters = []
    current_cluster = [sorted_points[0]]

    for point in sorted_points[1:]:
        avg_price = sum(p[0] for p in current_cluster) / len(current_cluster)
        if abs(point[0] - avg_price) <= threshold:
            current_cluster.append(point)
        else:
            clusters.append(current_cluster)
            current_cluster = [point]
    clusters.append(current_cluster)

    zones = []
    for cluster in clusters:
        avg_price = sum(p[0] for p in cluster) / len(cluster)
        zones.append({
            "price": avg_price,
            "touches": len(cluster),
            "points": cluster
        })

    return zones


class SupportResistanceBounceDetector(SetupDetector):
    """
    Scans for key S/R levels on H1/H4 and identifies bounces on M15.
    """

    def __init__(self, min_touches: int = 3):
        super().__init__(name="support_resistance", timeframes=["M15", "H1", "H4"])
        self.min_touches = min_touches

    def scan(self, symbol: str, candles_by_tf: dict[str, pd.DataFrame]) -> Optional[Setup]:
        df_m15 = candles_by_tf.get("M15")
        df_h1 = candles_by_tf.get("H1")
        df_h4 = candles_by_tf.get("H4")

        # 1. Sanity checks on inputs
        if df_m15 is None or len(df_m15) < 30:
            return None
        if df_h1 is None or len(df_h1) < 20:
            return None
        if df_h4 is None or len(df_h4) < 20:
            return None

        # 2. Calculate ATR and Swing Zones for Higher Timeframes
        h1_atr = calculate_atr(df_h1, 14)
        h4_atr = calculate_atr(df_h4, 14)

        h1_swings = get_swing_points(df_h1)
        h4_swings = get_swing_points(df_h4)

        h1_zones = cluster_zones(h1_swings, h1_atr)
        h4_zones = cluster_zones(h4_swings, h4_atr)

        # Filter significant zones (touches >= min_touches)
        sig_h1_zones = [z for z in h1_zones if z["touches"] >= self.min_touches]
        sig_h4_zones = [z for z in h4_zones if z["touches"] >= self.min_touches]

        # Combine all significant zones
        # We classify a zone's type dynamically based on its relation to current price
        all_zones = sig_h1_zones + sig_h4_zones
        if not all_zones:
            return None

        # 3. Analyze M15 price behavior
        latest_candle = df_m15.iloc[-1]
        prev_candle = df_m15.iloc[-2]
        
        m15_close = float(latest_candle['close'])
        m15_open = float(latest_candle['open'])
        m15_low = float(latest_candle['low'])
        m15_high = float(latest_candle['high'])
        m15_prev_low = float(prev_candle['low'])
        m15_prev_high = float(prev_candle['high'])
        m15_prev_close = float(prev_candle['close'])

        m15_atr = calculate_atr(df_m15, 14)
        rsi_val = calculate_rsi(df_m15, 14)
        
        pip_size = get_pip_size(symbol)
        spread_pips = float(latest_candle.get('spread', 0)) / 10.0 if 'spread' in latest_candle else 1.5

        # Check for bounce on each zone
        for zone in all_zones:
            zone_level = zone["price"]
            touches = zone["touches"]

            # Buy Bounce (Support)
            # Price must be above zone close, low approached zone close, and closed back away
            is_support_bounce = (
                m15_close > zone_level and
                min(m15_low, m15_prev_low) <= zone_level + (0.3 * m15_atr) and
                (m15_close > m15_open or m15_close > m15_prev_close)
            )

            # Sell Bounce (Resistance)
            # Price must be below zone close, high approached zone close, and closed back away
            is_resistance_bounce = (
                m15_close < zone_level and
                max(m15_high, m15_prev_high) >= zone_level - (0.3 * m15_atr) and
                (m15_close < m15_open or m15_close < m15_prev_close)
            )

            if is_support_bounce or is_resistance_bounce:
                side = "buy" if is_support_bounce else "sell"
                
                # Entry is close of M15 trigger candle
                entry = m15_close

                # SL is 1.5 ATR beyond the zone level
                if side == "buy":
                    sl = zone_level - (1.5 * m15_atr)
                else:
                    sl = zone_level + (1.5 * m15_atr)

                stop_distance = abs(entry - sl)

                # TP is nearest opposite zone or 2x stop distance
                tp = None
                if side == "buy":
                    # Nearest resistance zone above entry
                    res_zones = [z["price"] for z in all_zones if z["price"] > entry]
                    if res_zones:
                        tp = min(res_zones)
                else:
                    # Nearest support zone below entry
                    supp_zones = [z["price"] for z in all_zones if z["price"] < entry]
                    if supp_zones:
                        tp = max(supp_zones)

                # Default to 2x stop distance if no opposite zone or R:R is too tight
                default_tp = entry + (2.0 * stop_distance) if side == "buy" else entry - (2.0 * stop_distance)
                if tp is None:
                    tp = default_tp
                else:
                    # Verify opposite zone TP matches R:R limit
                    rr = abs(tp - entry) / stop_distance
                    if rr < settings.MIN_RR_RATIO:
                        tp = default_tp

                # 4. Raw Score calculation (Max 100)
                score = 0

                # Touches
                score += min(30, touches * 10)

                # HTF Alignment (is the level visible on both H1 and H4?)
                aligned_h4 = False
                for h4_z in sig_h4_zones:
                    if abs(h4_z["price"] - zone_level) <= 0.2 * h4_atr:
                        aligned_h4 = True
                        break
                if aligned_h4:
                    score += 20

                # RSI Confirmation
                if side == "buy" and rsi_val < 30:
                    score += 20
                elif side == "sell" and rsi_val > 70:
                    score += 20

                # Session Quality (London / New York sessions)
                # London overlap: 13:00 to 17:00 UTC (+15 pts)
                # London only: 08:00 to 13:00 UTC (+10 pts)
                timestamp_utc = latest_candle['time'].to_pydatetime().replace(tzinfo=timezone.utc)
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

                # Spread Filter (Tight spread = +15)
                if spread_pips <= 2.0:
                    score += 15

                # 5. Populate setup features dict
                features = {
                    "zone_strength": touches,
                    "hours_since_last_touch": float(round(abs(entry - zone_level) / pip_size, 1)), # proxy for zone closeness
                    "rsi_value": round(rsi_val, 1),
                    "session": session_name,
                    "spread_pips": round(spread_pips, 1),
                    "atr_pips": round(m15_atr / pip_size, 1),
                    "distance_from_zone_pips": round(abs(entry - zone_level) / pip_size, 1),
                    "recent_volatility": "High" if m15_atr > (h1_atr / 4) else "Low"
                }

                reason = (
                    f"Price bounced off a significant {side.upper()} zone at {zone_level:.{4 if 'XAU' not in symbol else 2}f} "
                    f"on M15. Level touched {touches} times. RSI is {rsi_val:.1f} and market session is {session_name}."
                )

                setup = Setup(
                    symbol=symbol,
                    side=side,
                    entry=entry,
                    stop_loss=sl,
                    take_profit=tp,
                    timeframe="M15",
                    detector_name="support_resistance",
                    raw_score=float(score),
                    features=features,
                    reasoning=reason
                )

                return setup

        return None
