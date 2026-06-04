import time
import requests
from typing import Dict, Any, Optional
from loguru import logger
from forex_copilot.config import settings, credentials
from forex_copilot.macro.cache import MacroCache

class FREDClient:
    """
    Client for retrieving macroeconomic data from the St. Louis Fed (FRED) API.
    """
    def __init__(self, cache: Optional[MacroCache] = None):
        self.api_key = getattr(credentials, "FRED_API_KEY", "")
        self.base_url = "https://api.stlouisfed.org/fred/series/observations"
        self.cache = cache or MacroCache()
        self.ttl = settings.MACRO_CACHE_TTL_FRED

    def _fetch_series(self, series_id: str, limit: int = 1000) -> Optional[list]:
        """
        Helper method to fetch observations for a given series from FRED API.
        """
        if not self.api_key or "dummy" in self.api_key or "your_fred_api_key" in self.api_key:
            logger.warning("FRED API key not configured or using placeholder.")
            return None

        params = {
            "series_id": series_id,
            "api_key": self.api_key,
            "file_type": "json",
            "sort_order": "desc",
            "limit": limit
        }

        try:
            response = requests.get(self.base_url, params=params, timeout=10)
            if response.status_code == 200:
                data = response.json()
                return data.get("observations", [])
            else:
                logger.error(f"FRED API error for series {series_id}: {response.status_code} - {response.text}")
        except Exception as e:
            logger.error(f"Failed to fetch FRED series {series_id}: {e}")
        return None

    def get_us_macro_snapshot(self) -> Dict[str, Any]:
        """
        Aggregates Federal Reserve economic indicators:
        - Interest Rate (Fed Funds Target/Effective) -> 'DFEDTARU'
        - CPI (YoY & trend over 3 months) -> 'CPIAUCSL'
        - Unemployment rate (3 months) -> 'UNRATE'
        - US 10-Year Bond Yield -> 'DGS10'
        - US 10-Year Real Yield -> 'DFII10'
        - Trade Weighted Dollar Index (30 days) -> 'DTWEXBGS'
        """
        cache_key = "us_macro_snapshot"
        cached_data, is_stale = self.cache.get(cache_key, self.ttl)

        # If cache is valid and not stale, return it
        if cached_data and not is_stale:
            return cached_data

        # Try to pull fresh data
        fresh_data = self._build_snapshot()
        if fresh_data:
            fresh_data["stale"] = False
            self.cache.set(cache_key, fresh_data)
            return fresh_data

        # If fresh fetch failed but cached data exists, return stale cached data
        if cached_data:
            cached_copy = dict(cached_data)
            cached_copy["stale"] = True
            return cached_copy

        # Fallback empty snapshot
        return {
            "fed_funds_rate": None,
            "cpi_yoy_pct": None,
            "cpi_trend": "unknown",
            "unemployment": None,
            "ten_year_yield": None,
            "ten_year_real_yield": None,
            "dollar_index_trend": "unknown",
            "dxy_history": [],
            "real_yield_history": [],
            "as_of": time.time(),
            "stale": True
        }

    def _build_snapshot(self) -> Optional[Dict[str, Any]]:
        # Fetch individual series
        # DFEDTARU: Fed Funds Target Rate (Upper Limit)
        # CPIAUCSL: Consumer Price Index for All Urban Consumers (13 months to compute YoY and trend)
        # UNRATE: Civilian Unemployment Rate (3 months)
        # DGS10: 10-Year Treasury Constant Maturity Rate
        # DFII10: 10-Year Treasury Inflation-Indexed Constant Maturity Rate (Real Yield)
        # DTWEXBGS: Trade Weighted U.S. Dollar Index (30 days)

        fed_funds_obs = self._fetch_series("DFEDTARU", limit=5)
        cpi_obs = self._fetch_series("CPIAUCSL", limit=15)
        unrate_obs = self._fetch_series("UNRATE", limit=5)
        dgs10_obs = self._fetch_series("DGS10", limit=5)
        dfii10_obs = self._fetch_series("DFII10", limit=90)
        dtwexbgs_obs = self._fetch_series("DTWEXBGS", limit=30)

        # Verify we got something
        if not (fed_funds_obs or cpi_obs or unrate_obs or dgs10_obs or dfii10_obs or dtwexbgs_obs):
            return None

        snapshot = {}

        # 1. Fed Funds Rate
        snapshot["fed_funds_rate"] = self._get_latest_value(fed_funds_obs)

        # 2. CPI (YoY % and trend)
        cpi_yoy_pct, cpi_trend = self._calculate_cpi_metrics(cpi_obs)
        snapshot["cpi_yoy_pct"] = cpi_yoy_pct
        snapshot["cpi_trend"] = cpi_trend

        # 3. Unemployment
        snapshot["unemployment"] = self._get_latest_value(unrate_obs)

        # 4. 10-Year Nominal Yield
        snapshot["ten_year_yield"] = self._get_latest_value(dgs10_obs)

        # 5. 10-Year Real Yield
        snapshot["ten_year_real_yield"] = self._get_latest_value(dfii10_obs)

        # 6. Dollar Index Trend
        snapshot["dollar_index_trend"] = self._calculate_dxy_trend(dtwexbgs_obs)

        # Histories for graphing
        snapshot["dxy_history"] = self._format_history(dtwexbgs_obs)
        snapshot["real_yield_history"] = self._format_history(dfii10_obs)

        snapshot["as_of"] = time.time()
        return snapshot

    def _get_latest_value(self, observations: Optional[list]) -> Optional[float]:
        if not observations:
            return None
        for obs in observations:
            val_str = obs.get("value")
            if val_str and val_str != ".":
                try:
                    return float(val_str)
                except ValueError:
                    continue
        return None

    def _calculate_cpi_metrics(self, observations: Optional[list]) -> tuple:
        if not observations or len(observations) < 13:
            return None, "unknown"

        # Observations are sorted desc, so observations[0] is latest
        # We need values to calculate YoY: latest vs 12 months ago
        # Let's extract values in chronological order
        clean_obs = []
        for o in observations:
            val_str = o.get("value")
            if val_str and val_str != ".":
                try:
                    clean_obs.append(float(val_str))
                except ValueError:
                    pass

        if len(clean_obs) < 13:
            return None, "unknown"

        # Since it's sorted desc:
        # clean_obs[0] = current month CPI
        # clean_obs[12] = CPI 12 months ago
        try:
            latest_cpi = clean_obs[0]
            cpi_12m_ago = clean_obs[12]
            cpi_yoy_pct = ((latest_cpi / cpi_12m_ago) - 1) * 100
            cpi_yoy_pct = round(cpi_yoy_pct, 2)

            # Compare current YoY with 3-months-ago YoY
            # 3 months ago YoY: clean_obs[3] vs clean_obs[15]
            if len(clean_obs) >= 16:
                cpi_3m = clean_obs[3]
                cpi_15m = clean_obs[15]
                cpi_yoy_3m_ago = ((cpi_3m / cpi_15m) - 1) * 100
                diff = cpi_yoy_pct - cpi_yoy_3m_ago
                if diff > 0.1:
                    trend = "rising"
                elif diff < -0.1:
                    trend = "falling"
                else:
                    trend = "stable"
            else:
                trend = "stable"

            return cpi_yoy_pct, trend
        except Exception:
            return None, "unknown"

    def _calculate_dxy_trend(self, observations: Optional[list]) -> str:
        if not observations or len(observations) < 5:
            return "flat"

        # Standard linear regression slope or basic start/end comparison over 30 days
        # Parse observations to float
        prices = []
        for o in observations:
            val_str = o.get("value")
            if val_str and val_str != ".":
                try:
                    prices.append(float(val_str))
                except ValueError:
                    pass

        if len(prices) < 5:
            return "flat"

        # observations are desc, so prices[0] is latest, prices[-1] is oldest (approx 30 days ago)
        # Reverse to chronological order
        prices.reverse()
        n = len(prices)
        x = list(range(n))
        y = prices

        # Compute simple linear regression slope
        x_mean = sum(x) / n
        y_mean = sum(y) / n
        num = sum((x[i] - x_mean) * (y[i] - y_mean) for i in range(n))
        den = sum((x[i] - x_mean) ** 2 for i in range(n))
        
        if den == 0:
            return "flat"

        slope = num / den
        # Threshold: if it moves more than 0.01% per unit of time or has significant overall shift
        pct_change = (y[-1] - y[0]) / y[0]
        
        if slope > 0.01 and pct_change > 0.002:
            return "rising"
        elif slope < -0.01 and pct_change < -0.002:
            return "falling"
        else:
            return "flat"

    def _format_history(self, observations: Optional[list]) -> list:
        if not observations:
            return []
        history = []
        for o in observations:
            val_str = o.get("value")
            if val_str and val_str != ".":
                try:
                    history.append({
                        "date": o.get("date"),
                        "value": float(val_str)
                    })
                except ValueError:
                    pass
        # Sort chronologically for dashboard charts
        history.sort(key=lambda x: x["date"])
        return history
