import unittest
from unittest.mock import patch, MagicMock
from forex_copilot.macro.cot_client import COTClient
from forex_copilot.macro.cache import MacroCache

class TestCOTClient(unittest.TestCase):
    def setUp(self):
        self.mock_cache = MagicMock(spec=MacroCache)
        self.mock_cache.get.return_value = (None, True)
        self.client = COTClient(cache=self.mock_cache)

    @patch("requests.get")
    def test_get_positioning_extremity_long(self, mock_get):
        # Build 52 weeks of mock data. To trigger stretched_long, the latest net positioning
        # must be in the top 10% (>90th percentile).
        # We will make the latest net position 100000, and historical values range from 10000 to 95000.
        history = []
        for i in range(52):
            if i == 0:
                history.append({
                    "noncomm_positions_long": "120000",
                    "noncomm_positions_short": "20000",
                    "report_date_as_yyyy_mm_dd": "2026-06-02T00:00:00"
                })
            else:
                # historical net = 50000
                history.append({
                    "noncomm_positions_long": "80000",
                    "noncomm_positions_short": "30000",
                    "report_date_as_yyyy_mm_dd": f"2026-05-{i:02d}T00:00:00"
                })

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = history
        mock_get.return_value = mock_resp

        res = self.client.get_positioning("EURUSD")
        self.assertEqual(res["net_position"], 100000)
        self.assertEqual(res["extremity_signal"], "stretched_long")
        self.assertEqual(res["long_pct"], 85.71)
        self.assertEqual(res["stale"], False)

    @patch("requests.get")
    def test_get_positioning_extremity_short(self, mock_get):
        # Stretched short (<10th percentile). Latest net position = -100000, history = 10000
        history = []
        for i in range(52):
            if i == 0:
                history.append({
                    "noncomm_positions_long": "10000",
                    "noncomm_positions_short": "110000",
                    "report_date_as_yyyy_mm_dd": "2026-06-02T00:00:00"
                })
            else:
                history.append({
                    "noncomm_positions_long": "50000",
                    "noncomm_positions_short": "40000",
                    "report_date_as_yyyy_mm_dd": f"2026-05-{i:02d}T00:00:00"
                })

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = history
        mock_get.return_value = mock_resp

        res = self.client.get_positioning("EURUSD")
        self.assertEqual(res["net_position"], -100000)
        self.assertEqual(res["extremity_signal"], "stretched_short")
        self.assertEqual(res["stale"], False)
