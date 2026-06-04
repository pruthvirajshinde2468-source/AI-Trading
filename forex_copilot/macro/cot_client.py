import time
import requests
from typing import Dict, Any, Optional
from loguru import logger
from forex_copilot.config import settings, credentials
from forex_copilot.macro.cache import MacroCache

class COTClient:
    """
    Client for retrieving CFTC Commitment of Traders (COT) weekly reports.
    Pulls historical data to calculate positioning extremity.
    """
    def __init__(self, cache: Optional[MacroCache] = None):
        self.base_url = "https://publicreporting.cftc.gov/resource/jun7-fc8e.json"
        self.cache = cache or MacroCache()
        self.ttl = settings.MACRO_CACHE_TTL_COT
        self.app_token = getattr(credentials, "CFTC_APP_TOKEN", "")

    def _fetch_history(self, contract_code: str) -> Optional[list]:
        """
        Fetches the last 52 weeks of CFTC COT reports for a specific contract.
        """
        # Socrata Query Parameters
        params = {
            "$where": f"cftc_contract_market_code='{contract_code}'",
            "$order": "report_date_as_yyyy_mm_dd DESC",
            "$limit": "52"
        }
        
        headers = {}
        if self.app_token:
            headers["X-App-Token"] = self.app_token

        try:
            response = requests.get(self.base_url, params=params, headers=headers, timeout=15)
            if response.status_code == 200:
                return response.json()
            else:
                logger.error(f"COT API error {response.status_code} for {contract_code}: {response.text}")
        except Exception as e:
            logger.error(f"Failed to fetch COT data for code {contract_code}: {e}")
        return None

    def get_positioning(self, pair: str) -> Dict[str, Any]:
        """
        Pulls and processes weekly positioning data.
        Supported pairs: 'EURUSD', 'XAUUSD'.
        """
        pair = pair.upper()
        if pair == "EURUSD":
            contract_code = "099741"  # EURO FX
        elif pair == "XAUUSD":
            contract_code = "088691"  # GOLD
        else:
            return {}

        cache_key = f"cot_{pair}"
        cached_data, is_stale = self.cache.get(cache_key, self.ttl)

        if cached_data and not is_stale:
            return cached_data

        fresh_data = self._build_positioning(contract_code)
        if fresh_data:
            fresh_data["stale"] = False
            self.cache.set(cache_key, fresh_data)
            return fresh_data

        if cached_data:
            cached_copy = dict(cached_data)
            cached_copy["stale"] = True
            return cached_copy

        return {
            "non_commercial_long": None,
            "non_commercial_short": None,
            "net_position": None,
            "net_change_week": None,
            "long_pct": None,
            "as_of_date": None,
            "extremity_signal": "neutral",
            "historical_net": [],
            "stale": True
        }

    def _build_positioning(self, contract_code: str) -> Optional[Dict[str, Any]]:
        history = self._fetch_history(contract_code)
        if not history:
            return None

        # Process CFTC response JSON
        # Values fields: 'noncomm_positions_long', 'noncomm_positions_short', 'report_date_as_yyyy_mm_dd'
        try:
            processed_history = []
            for row in history:
                longs = int(row.get("noncomm_positions_long", 0))
                shorts = int(row.get("noncomm_positions_short", 0))
                net = longs - shorts
                date = row.get("report_date_as_yyyy_mm_dd", "")[:10]  # yyyy-mm-dd
                processed_history.append({
                    "date": date,
                    "long": longs,
                    "short": shorts,
                    "net": net
                })

            if not processed_history:
                return None

            latest = processed_history[0]
            
            # Net positioning list sorted chronologically for stats & dashboard
            historical_net = [p["net"] for p in processed_history]
            
            # Compute 52-week percentiles
            min_net = min(historical_net)
            max_net = max(historical_net)
            range_net = max_net - min_net
            
            latest_net = latest["net"]
            
            if range_net > 0:
                percentile = (latest_net - min_net) / range_net
            else:
                percentile = 0.5

            if percentile >= 0.90:
                extremity = "stretched_long"
            elif percentile <= 0.10:
                extremity = "stretched_short"
            else:
                extremity = "neutral"

            # Compute weekly change in net position
            net_change_week = 0
            if len(processed_history) > 1:
                net_change_week = latest_net - processed_history[1]["net"]

            total_non_comm = latest["long"] + latest["short"]
            long_pct = (latest["long"] / total_non_comm * 100) if total_non_comm > 0 else 50.0

            # Chronological history format for chart
            chart_history = list(processed_history)
            chart_history.reverse()

            return {
                "non_commercial_long": latest["long"],
                "non_commercial_short": latest["short"],
                "net_position": latest_net,
                "net_change_week": net_change_week,
                "long_pct": round(long_pct, 2),
                "as_of_date": latest["date"],
                "extremity_signal": extremity,
                "historical_net": chart_history,
                "percentile_52w": round(percentile * 100, 2)
            }
        except Exception as e:
            logger.error(f"Error parsing COT data: {e}")
            return None
