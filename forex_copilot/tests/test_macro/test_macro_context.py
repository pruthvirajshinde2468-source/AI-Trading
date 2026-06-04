import unittest
from unittest.mock import patch, MagicMock
from forex_copilot.macro.macro_context import MacroContext

class TestMacroContext(unittest.TestCase):
    @patch("forex_copilot.macro.macro_context.FREDClient")
    @patch("forex_copilot.macro.macro_context.ECBClient")
    @patch("forex_copilot.macro.macro_context.COTClient")
    @patch("forex_copilot.macro.macro_context.CalendarClient")
    def test_get_context_for_pair_eurusd_success(self, mock_cal, mock_cot, mock_ecb, mock_fred):
        # Setup mock instances
        fred_inst = mock_fred.return_value
        ecb_inst = mock_ecb.return_value
        cot_inst = mock_cot.return_value
        cal_inst = mock_cal.return_value

        fred_inst.get_us_macro_snapshot.return_value = {
            "fed_funds_rate": 5.25,
            "cpi_yoy_pct": 3.4,
            "cpi_trend": "stable",
            "dollar_index_trend": "rising",
            "stale": False
        }
        
        ecb_inst.get_eu_macro_snapshot.return_value = {
            "ecb_deposit_rate": 4.0,
            "hicp_yoy_pct": 2.4,
            "hicp_trend": "falling",
            "stale": False
        }

        cot_inst.get_positioning.return_value = {
            "net_position": 50000,
            "extremity_signal": "neutral",
            "long_pct": 60.0,
            "net_change_week": 5000,
            "as_of_date": "2026-06-02",
            "stale": False
        }

        cal_inst.get_upcoming_high_impact.return_value = [
            {"time": "2026-06-04T13:30:00Z", "name": "CPI", "impact": "High", "currency": "USD"}
        ]

        # Patch _calculate_rate_diff_direction to return "widening" for testing
        with patch.object(MacroContext, "_calculate_rate_diff_direction", return_value="widening"):
            mc = MacroContext()
            ctx = mc.get_context_for_pair("EURUSD")

            self.assertEqual(ctx["symbol"], "EURUSD")
            self.assertEqual(ctx["rate_differential"], 1.25)
            self.assertEqual(ctx["rate_diff_direction"], "widening")
            self.assertEqual(ctx["us_inflation_yoy"], 3.4)
            self.assertEqual(ctx["eu_inflation_yoy"], 2.4)
            self.assertEqual(ctx["macro_bias"], "bearish")
            self.assertEqual(len(ctx["upcoming_events"]), 1)
            self.assertEqual(len(ctx["stale_fields"]), 0)

    @patch("forex_copilot.macro.macro_context.FREDClient")
    @patch("forex_copilot.macro.macro_context.ECBClient")
    @patch("forex_copilot.macro.macro_context.COTClient")
    @patch("forex_copilot.macro.macro_context.CalendarClient")
    def test_get_context_partial_failure_stale(self, mock_cal, mock_cot, mock_ecb, mock_fred):
        fred_inst = mock_fred.return_value
        ecb_inst = mock_ecb.return_value
        cot_inst = mock_cot.return_value
        cal_inst = mock_cal.return_value

        # Make ECB fail
        ecb_inst.get_eu_macro_snapshot.side_effect = Exception("ECB Stats Server Down")
        
        # Fred returns normal stale info
        fred_inst.get_us_macro_snapshot.return_value = {
            "fed_funds_rate": 5.25,
            "cpi_yoy_pct": 3.4,
            "cpi_trend": "stable",
            "stale": True
        }

        cot_inst.get_positioning.return_value = {
            "net_position": 50000,
            "stale": False
        }
        cal_inst.get_upcoming_high_impact.return_value = []

        mc = MacroContext()
        ctx = mc.get_context_for_pair("EURUSD")

        # Confirm EU stats failed but system didn't crash
        self.assertIn("eu_inflation", ctx["stale_fields"])
        self.assertIn("us_inflation", ctx["stale_fields"])  # FRED is stale
        self.assertIsNone(ctx["eu_inflation_yoy"])
        self.assertEqual(ctx["us_inflation_yoy"], 3.4)
