import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock
from forex_copilot.macro.calendar_client import CalendarClient
from forex_copilot.macro.cache import MacroCache

class TestCalendarClient(unittest.TestCase):
    def setUp(self):
        self.mock_cache = MagicMock(spec=MacroCache)
        self.mock_cache.get.return_value = (None, True)
        self.client = CalendarClient(cache=self.mock_cache)

    def test_get_upcoming_high_impact_filtering(self):
        now_utc = datetime.now(timezone.utc)
        event_time_1 = (now_utc + timedelta(hours=2)).isoformat()
        event_time_2 = (now_utc + timedelta(hours=5)).isoformat()
        event_time_low = (now_utc + timedelta(hours=1)).isoformat()
        
        events = [
            # Event 1: High impact EUR inside 24h
            {
                "title": "ECB Press Conference",
                "country": "EUR",
                "impact": "High",
                "date": event_time_1
            },
            # Event 2: High impact USD inside 24h
            {
                "title": "Non-Farm Payrolls",
                "country": "USD",
                "impact": "High",
                "date": event_time_2
            },
            # Event 3: Low impact USD inside 24h
            {
                "title": "Unimportant speech",
                "country": "USD",
                "impact": "Low",
                "date": event_time_low
            },
            # Event 4: High impact AUD inside 24h (filtered out)
            {
                "title": "RBA Rate Statement",
                "country": "AUD",
                "impact": "High",
                "date": event_time_1
            }
        ]

        with patch.object(self.client, "get_raw_events", return_value=events):
            upcoming = self.client.get_upcoming_high_impact(["EUR", "USD"], hours_ahead=24)
            
            self.assertEqual(len(upcoming), 2)
            self.assertEqual(upcoming[0]["name"], "ECB Press Conference")
            self.assertEqual(upcoming[1]["name"], "Non-Farm Payrolls")

    def test_is_in_news_window(self):
        now_utc = datetime.now(timezone.utc)
        event_time = (now_utc + timedelta(minutes=10)).isoformat()
        
        events = [
            {
                "title": "CPI Report",
                "country": "USD",
                "impact": "High",
                "date": event_time
            }
        ]
        
        with patch.object(self.client, "get_raw_events", return_value=events):
            # Check for XAUUSD (which watches USD events)
            in_window = self.client.is_in_news_window("XAUUSD", buffer_before=30, buffer_after=60)
            self.assertTrue(in_window)
            
            # Check 1 hour after the event
            future_ts = (now_utc + timedelta(hours=2)).timestamp()
            in_window_future = self.client.is_in_news_window("XAUUSD", ts=future_ts, buffer_before=30, buffer_after=60)
            self.assertFalse(in_window_future)
            
            # Check for EURUSD (which watches USD and EUR)
            in_window_eurusd = self.client.is_in_news_window("EURUSD", buffer_before=30, buffer_after=60)
            self.assertTrue(in_window_eurusd)
