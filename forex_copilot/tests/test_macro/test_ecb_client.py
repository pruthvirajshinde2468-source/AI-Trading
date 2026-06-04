import unittest
from unittest.mock import patch, MagicMock
from forex_copilot.macro.ecb_client import ECBClient
from forex_copilot.macro.cache import MacroCache

class TestECBClient(unittest.TestCase):
    def setUp(self):
        self.mock_cache = MagicMock(spec=MacroCache)
        self.mock_cache.get.return_value = (None, True)
        self.client = ECBClient(cache=self.mock_cache)

    @patch("requests.get")
    def test_fetch_series_retry_on_503(self, mock_get):
        # First call fails with 503, second succeeds
        resp_503 = MagicMock()
        resp_503.status_code = 503
        resp_503.text = "Service Unavailable"

        resp_200 = MagicMock()
        resp_200.status_code = 200
        resp_200.json.return_value = {"dataSets": []}

        mock_get.side_effect = [resp_503, resp_200]

        res = self.client._fetch_series("FM", "D.U2.EUR.4F.KR.DFR.LEV")
        self.assertIsNotNone(res)
        self.assertEqual(mock_get.call_count, 2)

    def test_parse_sdmx_json_structure(self):
        # Nested SDMX format mock
        sdmx_mock = {
            "dataSets": [
                {
                    "series": {
                        "0:0:0:0": {
                            "observations": {
                                "0": [4.0],
                                "1": [4.25]
                            }
                        }
                    }
                }
            ],
            "structure": {
                "dimensions": {
                    "observation": [
                        {
                            "id": "TIME_PERIOD",
                            "values": [
                                {"id": "2026-05-01"},
                                {"id": "2026-06-01"}
                            ]
                        }
                    ]
                }
            }
        }
        res = self.client._parse_sdmx_json(sdmx_mock)
        self.assertEqual(len(res), 2)
        self.assertEqual(res[0], ("2026-05-01", 4.0))
        self.assertEqual(res[1], ("2026-06-01", 4.25))
