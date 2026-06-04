import time
from typing import Dict, Any, Optional
from forex_copilot.config import settings
from forex_copilot.macro.cache import MacroCache
from forex_copilot.macro.fred_client import FREDClient

class GoldDrivers:
    """
    Computes composite fundamental driver metrics for Gold (XAUUSD).
    Gold is primarily driven by US Dollar strength (DXY) and Real Yields (10-Year TIPS yield).
    """
    def __init__(self, fred_client: Optional[FREDClient] = None, cache: Optional[MacroCache] = None):
        self.fred_client = fred_client or FREDClient()
        self.cache = cache or MacroCache()
        self.ttl = settings.MACRO_CACHE_TTL_GOLD

    def get_gold_context(self) -> Dict[str, Any]:
        cache_key = "gold_drivers_context"
        cached_data, is_stale = self.cache.get(cache_key, self.ttl)

        if cached_data and not is_stale:
            return cached_data

        fresh_data = self._build_gold_context()
        if fresh_data:
            fresh_data["stale"] = False
            self.cache.set(cache_key, fresh_data)
            return fresh_data

        if cached_data:
            cached_copy = dict(cached_data)
            cached_copy["stale"] = True
            return cached_copy

        return {
            "dxy_trend_30d": "unknown",
            "real_yield_10y": None,
            "real_yield_trend_30d": "unknown",
            "fundamental_bias": "neutral",
            "bias_strength": 0.5,
            "as_of": time.time(),
            "stale": True
        }

    def _build_gold_context(self) -> Optional[Dict[str, Any]]:
        # Get US macro snapshot to reuse FRED data
        us_snap = self.fred_client.get_us_macro_snapshot()
        
        real_yield = us_snap.get("ten_year_real_yield")
        dxy_trend = us_snap.get("dollar_index_trend", "flat")
        real_yield_history = us_snap.get("real_yield_history", [])

        # Calculate real yield trend over 30 days
        real_yield_trend = self._calculate_real_yield_trend(real_yield_history)

        # Determine fundamental bias
        # Bearish: Rising DXY and Rising Real Yields
        # Bullish: Falling DXY and Falling Real Yields
        # Mixed/Neutral: Opposite directions, or flat
        bias = "neutral"
        strength = 0.5

        if dxy_trend == "rising" and real_yield_trend == "rising":
            bias = "bearish"
            strength = 0.8
        elif dxy_trend == "falling" and real_yield_trend == "falling":
            bias = "bullish"
            strength = 0.8
        elif dxy_trend == "rising" and real_yield_trend == "falling":
            # Real yield falling supports gold, DXY rising hurts it
            bias = "neutral"
            strength = 0.5
        elif dxy_trend == "falling" and real_yield_trend == "rising":
            # Real yield rising hurts gold, DXY falling supports it
            bias = "neutral"
            strength = 0.5
        elif dxy_trend == "flat" and real_yield_trend == "falling":
            bias = "bullish"
            strength = 0.6
        elif dxy_trend == "flat" and real_yield_trend == "rising":
            bias = "bearish"
            strength = 0.6
        elif dxy_trend == "falling" and real_yield_trend == "flat":
            bias = "bullish"
            strength = 0.6
        elif dxy_trend == "rising" and real_yield_trend == "flat":
            bias = "bearish"
            strength = 0.6

        return {
            "dxy_trend_30d": dxy_trend,
            "real_yield_10y": real_yield,
            "real_yield_trend_30d": real_yield_trend,
            "fundamental_bias": bias,
            "bias_strength": strength,
            "as_of": time.time()
        }

    def _calculate_real_yield_trend(self, history: list) -> str:
        if not history or len(history) < 5:
            return "flat"

        # Use last 30 observations of real yield
        subset = history[-30:] if len(history) > 30 else history
        yields = [item["value"] for item in subset]
        
        # Simple start vs end check with threshold
        start = sum(yields[:3]) / len(yields[:3])
        end = sum(yields[-3:]) / len(yields[-3:])
        diff = end - start

        # A change of more than 0.10 percentage points (10 bps) is significant
        if diff > 0.10:
            return "rising"
        elif diff < -0.10:
            return "falling"
        else:
            return "flat"
        
