import unittest
from unittest.mock import patch, MagicMock
from forex_copilot.macro.fred_client import FREDClient
from forex_copilot.macro.cache import MacroCache

class TestFREDClient(unittest.TestCase):
    def setUp(self):
        self.mock_cache = MagicMock(spec=MacroCache)
        # Mock Cache get to return nothing by default
        self.mock_cache.get.return_value = (None, True)
        self.client = FREDClient(cache=self.mock_cache)

    @patch("requests.get")
    def test_fetch_series_success(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "observations": [
                {"date": "2026-06-04", "value": "5.25"},
                {"date": "2026-06-03", "value": "5.25"}
            ]
        }
        mock_get.return_value = mock_response
        self.client.api_key = "test_key"
        
        res = self.client._fetch_series("DFEDTARU")
        self.assertEqual(len(res), 2)
        self.assertEqual(res[0]["value"], "5.25")

    @patch("requests.get")
    def test_get_us_macro_snapshot_calc(self, mock_get):
        # We need mock_get to return appropriate values for the different series queried in _build_snapshot
        # 1. DFEDTARU
        # 2. CPIAUCSL (requires 13+ observations to calculate YoY)
        # 3. UNRATE
        # 4. DGS10
        # 5. DFII10
        # 6. DTWEXBGS
        
        self.client.api_key = "test_key"
        
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        
        # We will cycle through custom outputs depending on parameters passed to mock_get
        def side_effect(*args, **kwargs):
            params = kwargs.get("params", {})
            series_id = params.get("series_id")
            
            resp = MagicMock()
            resp.status_code = 200
            
            if series_id == "DFEDTARU":
                resp.json.return_value = {"observations": [{"date": "2026-06-04", "value": "5.25"}]}
            elif series_id == "CPIAUCSL":
                # Returns 16 observations to cover CPI trend calculation
                obs = []
                # Make CPI values: latest = 300, 3 months ago = 295, 12 months ago = 290, 15 months ago = 285
                # YoY: (300/290 - 1)*100 = 3.44%
                # 3mo ago YoY: (295/285 - 1)*100 = 3.50% -> trend = stable (diff is -0.06)
                for i in range(16):
                    val = 300 - (i * 1.5)
                    obs.append({"date": f"2026-{6-i:02d}-01" if 6-i > 0 else f"2025-{18-i:02d}-01", "value": str(val)})
                resp.json.return_value = {"observations": obs}
            elif series_id == "UNRATE":
                resp.json.return_value = {"observations": [{"date": "2026-06-04", "value": "4.0"}]}
            elif series_id == "DGS10":
                resp.json.return_value = {"observations": [{"date": "2026-06-04", "value": "4.25"}]}
            elif series_id == "DFII10":
                # Real yield
                resp.json.return_value = {"observations": [{"date": "2026-06-04", "value": "2.0"}]}
            elif series_id == "DTWEXBGS":
                # DXY index over 30 days
                obs = [{"date": f"2026-05-{i:02d}", "value": "104.5"} for i in range(1, 31)]
                resp.json.return_value = {"observations": obs}
            else:
                resp.json.return_value = {"observations": []}
                
            return resp

        mock_get.side_effect = side_effect
        
        snap = self.client.get_us_macro_snapshot()
        self.assertEqual(snap["fed_funds_rate"], 5.25)
        self.assertEqual(snap["unemployment"], 4.0)
        self.assertEqual(snap["ten_year_yield"], 4.25)
        self.assertEqual(snap["ten_year_real_yield"], 2.0)
        self.assertIsNotNone(snap["cpi_yoy_pct"])
        self.assertEqual(snap["stale"], False)
