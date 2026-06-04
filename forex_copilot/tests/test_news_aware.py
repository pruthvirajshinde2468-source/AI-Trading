"""
NewsAwarenessDetector Tests

Covers:
- NFP window correctly blocks
- Window clears after 60-minute post-event mark
- ForexFactory JSON parser handles missing/malformed fields safely
"""

import json
import os
import time
import pytest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, mock_open, MagicMock

from forex_copilot.detectors.news_aware import NewsAwarenessDetector


def _make_event(title: str, country: str, impact: str, event_dt: datetime) -> dict:
    return {
        "title": title,
        "country": country,
        "impact": impact,
        "date": event_dt.isoformat(),
    }


def _utc(hour: int, minute: int = 0) -> datetime:
    return datetime.now(timezone.utc).replace(hour=hour, minute=minute, second=0, microsecond=0)


# ---------------------------------------------------------------------------
# NFP window correctly blocks
# ---------------------------------------------------------------------------

class TestNFPWindow:

    def _detector_with_events(self, events: list) -> NewsAwarenessDetector:
        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            return det

    def test_blocks_inside_pre_window(self):
        """30 min before NFP should be blocked."""
        nfp_time = _utc(13, 30)  # e.g. 13:30 UTC
        events = [_make_event("Non-Farm Payrolls", "USD", "High", nfp_time)]

        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            check_time = nfp_time - timedelta(minutes=25)
            assert det.is_in_news_window("EURUSD", check_time) is True

    def test_blocks_at_exact_event_time(self):
        nfp_time = _utc(13, 30)
        events = [_make_event("Non-Farm Payrolls", "USD", "High", nfp_time)]

        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            assert det.is_in_news_window("EURUSD", nfp_time) is True

    def test_blocks_inside_post_window(self):
        """45 min after NFP should still be blocked."""
        nfp_time = _utc(13, 30)
        events = [_make_event("Non-Farm Payrolls", "USD", "High", nfp_time)]

        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            check_time = nfp_time + timedelta(minutes=45)
            assert det.is_in_news_window("EURUSD", check_time) is True

    def test_gold_blocked_on_usd_event(self):
        """XAUUSD should be blocked by USD high-impact events."""
        nfp_time = _utc(13, 30)
        events = [_make_event("Non-Farm Payrolls", "USD", "High", nfp_time)]

        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            assert det.is_in_news_window("XAUUSD", nfp_time) is True


# ---------------------------------------------------------------------------
# Window clears after event
# ---------------------------------------------------------------------------

class TestWindowClears:

    def test_clears_after_60_min(self):
        """Exactly 61 minutes after event: should NOT be blocked."""
        nfp_time = _utc(13, 30)
        events = [_make_event("Non-Farm Payrolls", "USD", "High", nfp_time)]

        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            check_time = nfp_time + timedelta(minutes=61)
            assert det.is_in_news_window("EURUSD", check_time) is False

    def test_clears_31_min_before(self):
        """31 minutes before event: should NOT be blocked."""
        nfp_time = _utc(13, 30)
        events = [_make_event("Non-Farm Payrolls", "USD", "High", nfp_time)]

        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            check_time = nfp_time - timedelta(minutes=31)
            assert det.is_in_news_window("EURUSD", check_time) is False

    def test_medium_impact_never_blocks(self):
        """Medium-impact events should not trigger the pause."""
        medium_time = _utc(14, 0)
        events = [_make_event("Retail Sales", "USD", "Medium", medium_time)]

        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            assert det.is_in_news_window("EURUSD", medium_time) is False

    def test_irrelevant_currency_does_not_block(self):
        """A GBP event should not block a EURUSD scan."""
        event_time = _utc(9, 0)
        events = [_make_event("UK GDP", "GBP", "High", event_time)]

        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            assert det.is_in_news_window("EURUSD", event_time) is False


# ---------------------------------------------------------------------------
# ForexFactory JSON parser handles missing fields safely
# ---------------------------------------------------------------------------

class TestJSONParserSafety:

    def test_event_missing_impact_skipped(self):
        """Events with no impact field are skipped without raising."""
        nfp_time = _utc(13, 30)
        events = [
            {"title": "CPI", "country": "USD", "date": nfp_time.isoformat()},  # no impact
        ]
        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            assert det.is_in_news_window("EURUSD", nfp_time) is False

    def test_event_missing_country_skipped(self):
        """Events with no country field are skipped without raising."""
        nfp_time = _utc(13, 30)
        events = [
            {"title": "CPI", "impact": "High", "date": nfp_time.isoformat()},  # no country
        ]
        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            assert det.is_in_news_window("EURUSD", nfp_time) is False

    def test_event_missing_date_skipped(self):
        """Events with no date field are skipped without raising."""
        nfp_time = _utc(13, 30)
        events = [
            {"title": "NFP", "country": "USD", "impact": "High"},  # no date
        ]
        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            assert det.is_in_news_window("EURUSD", nfp_time) is False

    def test_event_bad_date_format_skipped(self):
        """Events with unparseable date are skipped without raising."""
        nfp_time = _utc(13, 30)
        events = [
            {"title": "NFP", "country": "USD", "impact": "High", "date": "not-a-date"},
        ]
        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            assert det.is_in_news_window("EURUSD", nfp_time) is False

    def test_empty_event_list_safe(self):
        """An empty calendar returns False cleanly."""
        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=[]):
            assert det.is_in_news_window("EURUSD", datetime.now(timezone.utc)) is False

    def test_mixed_valid_and_invalid_events(self):
        """
        A list with some malformed entries and one valid high-impact event
        correctly fires on the valid event while skipping bad ones.
        """
        nfp_time = _utc(13, 30)
        events = [
            {"title": "Bad entry"},                                               # completely malformed
            {"title": "CPI", "country": "USD", "impact": "High", "date": "???"},  # bad date
            _make_event("NFP", "USD", "High", nfp_time),                         # valid
        ]
        det = NewsAwarenessDetector()
        with patch.object(det, "load_events", return_value=events):
            check_time = nfp_time - timedelta(minutes=10)
            assert det.is_in_news_window("EURUSD", check_time) is True


# ---------------------------------------------------------------------------
# get_currencies_for_symbol
# ---------------------------------------------------------------------------

class TestGetCurrencies:

    def test_eurusd_returns_both(self):
        det = NewsAwarenessDetector()
        assert set(det.get_currencies_for_symbol("EURUSD")) == {"EUR", "USD"}

    def test_xauusd_returns_usd(self):
        det = NewsAwarenessDetector()
        assert "USD" in det.get_currencies_for_symbol("XAUUSD")

    def test_unknown_symbol_returns_empty(self):
        det = NewsAwarenessDetector()
        assert det.get_currencies_for_symbol("BTCETH") == []
