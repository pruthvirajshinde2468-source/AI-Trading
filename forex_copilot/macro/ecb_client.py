import time
import requests
from typing import Dict, Any, Optional
from loguru import logger
from forex_copilot.config import settings
from forex_copilot.macro.cache import MacroCache

class ECBClient:
    """
    Client for retrieving European Central Bank (ECB) statistical data.
    Uses the ECB's public SDMX-JSON REST API.
    """
    def __init__(self, cache: Optional[MacroCache] = None):
        self.base_url = "https://data-api.ecb.europa.eu/service/data"
        self.cache = cache or MacroCache()
        self.ttl = settings.MACRO_CACHE_TTL_ECB

    def _fetch_series(self, flow_ref: str, key: str, detail: str = "dataonly") -> Optional[dict]:
        """
        Fetches a series in SDMX-JSON format.
        Retries once on 503 Service Unavailable.
        """
        url = f"{self.base_url}/{flow_ref}/{key}"
        params = {
            "format": "jsondata",
            "detail": detail
        }

        for attempt in [1, 2]:
            try:
                response = requests.get(url, params=params, timeout=15)
                if response.status_code == 200:
                    return response.json()
                elif response.status_code == 503 and attempt == 1:
                    logger.warning("ECB service returned 503. Retrying in 2 seconds...")
                    time.sleep(2)
                    continue
                else:
                    logger.error(f"ECB API error {response.status_code} for {flow_ref}/{key}: {response.text}")
                    break
            except Exception as e:
                logger.error(f"Failed to fetch ECB data for {flow_ref}/{key}: {e}")
                if attempt == 1:
                    time.sleep(2)
                    continue
                break
        return None

    def _parse_sdmx_json(self, data: Optional[dict]) -> list:
        """
        Parses ECB SDMX-JSON structure into a list of (date, value) tuples sorted chronologically.
        """
        if not data:
            return []

        try:
            # Navigate nested structure
            data_sets = data.get("dataSets", [])
            if not data_sets:
                return []
            
            series = data_sets[0].get("series", {})
            if not series:
                return []

            # Typically there is only one series key in the returned dictionary
            series_key = list(series.keys())[0]
            obs = series[series_key].get("observations", {})

            structure = data.get("structure", {})
            dimensions = structure.get("dimensions", {})
            observation_dimensions = dimensions.get("observation", [])
            
            # Find the time dimension index and values
            time_dim = next((d for d in observation_dimensions if d.get("id") == "TIME_PERIOD"), None)
            if not time_dim:
                return []

            time_values = [v.get("id") for v in time_dim.get("values", [])]

            parsed = []
            for obs_idx, obs_val in obs.items():
                idx = int(obs_idx)
                if idx < len(time_values):
                    date = time_values[idx]
                    val = obs_val[0]  # Value is usually the first item in the observations array
                    if val is not None:
                        try:
                            parsed.append((date, float(val)))
                        except ValueError:
                            pass

            # Sort chronologically
            parsed.sort(key=lambda x: x[0])
            return parsed
        except Exception as e:
            logger.error(f"Error parsing ECB SDMX-JSON: {e}")
            return []

    def get_eu_macro_snapshot(self) -> Dict[str, Any]:
        """
        Aggregates European Central Bank data:
        - Deposit Facility Rate: FM.D.U2.EUR.4F.KR.DFR.LEV
        - HICP YoY Inflation: ICP.M.U2.N.000000.4.ANR
        - Unemployment rate: LFS.M.I9.S.UNEHRT.TOTAL0.15_74.T
        """
        cache_key = "eu_macro_snapshot"
        cached_data, is_stale = self.cache.get(cache_key, self.ttl)

        if cached_data and not is_stale:
            return cached_data

        fresh_data = self._build_snapshot()
        if fresh_data:
            fresh_data["stale"] = False
            self.cache.set(cache_key, fresh_data)
            return fresh_data

        if cached_data:
            cached_copy = dict(cached_data)
            cached_copy["stale"] = True
            return cached_copy

        return {
            "ecb_deposit_rate": None,
            "hicp_yoy_pct": None,
            "hicp_trend": "unknown",
            "eu_unemployment": None,
            "as_of": time.time(),
            "stale": True
        }

    def _build_snapshot(self) -> Optional[Dict[str, Any]]:
        # Fetch ECB series
        dfr_raw = self._fetch_series("FM", "D.U2.EUR.4F.KR.DFR.LEV")
        hicp_raw = self._fetch_series("ICP", "M.U2.N.000000.4.ANR")
        unemp_raw = self._fetch_series("LFS", "M.I9.S.UNEHRT.TOTAL0.15_74.T")

        if not (dfr_raw or hicp_raw or unemp_raw):
            return None

        dfr_history = self._parse_sdmx_json(dfr_raw)
        hicp_history = self._parse_sdmx_json(hicp_raw)
        unemp_history = self._parse_sdmx_json(unemp_raw)

        snapshot = {}

        # DFR is daily, take latest
        snapshot["ecb_deposit_rate"] = dfr_history[-1][1] if dfr_history else None

        # HICP YoY
        if hicp_history:
            latest_hicp = hicp_history[-1][1]
            snapshot["hicp_yoy_pct"] = latest_hicp
            
            # Trend: compare latest vs 3 months ago (index -1 vs index -4)
            if len(hicp_history) >= 4:
                prev_hicp = hicp_history[-4][1]
                diff = latest_hicp - prev_hicp
                if diff > 0.1:
                    snapshot["hicp_trend"] = "rising"
                elif diff < -0.1:
                    snapshot["hicp_trend"] = "falling"
                else:
                    snapshot["hicp_trend"] = "stable"
            else:
                snapshot["hicp_trend"] = "stable"
        else:
            snapshot["hicp_yoy_pct"] = None
            snapshot["hicp_trend"] = "unknown"

        # Unemployment
        snapshot["eu_unemployment"] = unemp_history[-1][1] if unemp_history else None
        snapshot["as_of"] = time.time()

        return snapshot
