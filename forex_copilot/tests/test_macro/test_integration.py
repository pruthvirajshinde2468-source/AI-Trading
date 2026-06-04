import unittest
from unittest.mock import patch, MagicMock
from forex_copilot.ai.claude_client import ClaudeReviewer

class TestIntegrationMacro(unittest.TestCase):
    @patch("anthropic.Anthropic")
    def test_review_setup_with_macro_context(self, mock_anthropic):
        # Mock setup dataclass
        mock_setup = MagicMock()
        mock_setup.symbol = "EURUSD"
        mock_setup.side = "BUY"
        mock_setup.timeframe = "M15"
        mock_setup.entry = 1.0850
        mock_setup.stop_loss = 1.0800
        mock_setup.take_profit = 1.0950
        mock_setup.raw_score = 80.0
        mock_setup.detector_name = "support_resistance"
        mock_setup.features = {"touches": 4}

        # Mock account context
        account_context = {
            "balance": 10000.0,
            "daily_pnl_pct": 0.01,
            "remaining_budget": 300.0,
            "suggestions_today": 2
        }

        # Mock macro context
        macro_context = {
            "symbol": "EURUSD",
            "rate_differential": 1.25,
            "rate_diff_direction": "widening",
            "us_inflation_yoy": 3.4,
            "us_inflation_trend": "stable",
            "eu_inflation_yoy": 2.4,
            "eu_inflation_trend": "falling",
            "positioning": {
                "net_position": 50000,
                "extremity_signal": "neutral"
            },
            "macro_bias": "bearish",
            "macro_bias_reasoning": "US-EU rate differential is widening.",
            "upcoming_events": [
                {"name": "ECB Press Conference", "currency": "EUR"}
            ]
        }

        # Mock Claude response
        mock_client = mock_anthropic.return_value
        mock_message = MagicMock()
        mock_message.content = [MagicMock(text='{"confidence": 75, "reasoning": "Macro bias bearish contradicts setup, caution advised.", "red_flags": ["Macro bias bearish contradicts setup."]}')]
        mock_message.usage.input_tokens = 500
        mock_message.usage.output_tokens = 100
        mock_client.messages.create.return_value = mock_message

        # Instantiate reviewer and execute
        reviewer = ClaudeReviewer(api_key="sk-ant-api03-validkeyhere")
        
        # Override client check
        reviewer.client = mock_client

        review = reviewer.review_setup(mock_setup, account_context, macro_context=macro_context)

        self.assertEqual(review["confidence"], 75)
        self.assertIn("Macro bias bearish contradicts setup", review["red_flags"][0])

        # Verify mock create arguments include macro context string
        args, kwargs = mock_client.messages.create.call_args
        prompt_content = kwargs["messages"][0]["content"]
        
        self.assertIn("Macro context for EURUSD:", prompt_content)
        self.assertIn("Rate differential: 1.25% (widening)", prompt_content)
        self.assertIn("US-EU rate differential is widening", prompt_content)
        self.assertIn("ECB Press Conference (EUR)", prompt_content)
