import time
import requests
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional
from loguru import logger
from forex_copilot.config import settings
from forex_copilot.macro.cache import MacroCache

class CalendarClient:
    """
    Client for retrieving economic calendar data from the ForexFactory feed (via faireconomy.media).
    """
    def __init__(self, cache: Optional[MacroCache] = None):
        self.url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
        self.cache = cache or MacroCache()
        self.ttl = settings.MACRO_CACHE_TTL_CALENDAR

    def _fetch_calendar(self) -> Optional[list]:
        try:
            response = requests.get(self.url, timeout=10)
            if response.status_code == 200:
                return response.json()
            else:
                logger.error(f"Calendar API error {response.status_code}: {response.text}")
        except Exception as e:
            logger.error(f"Failed to fetch economic calendar: {e}")
        return None

    def get_raw_events(self) -> List[Dict[str, Any]]:
        """
        Gets the full list of events for the week, with local caching.
        """
        cache_key = "economic_calendar"
        cached_data, is_stale = self.cache.get(cache_key, self.ttl)

        if cached_data and not is_stale:
            return cached_data

        fresh_data = self._fetch_calendar()
        if fresh_data:
            self.cache.set(cache_key, fresh_data)
            return fresh_data

        if cached_data:
            return cached_data

        return []

    def get_upcoming_high_impact(self, currencies: List[str], hours_ahead: int = 24) -> List[Dict[str, Any]]:
        """
        Retrieves high-impact events for given currencies within next hours_ahead.
        """
        events = self.get_raw_events()
        if not events:
            return []

        currencies = [c.upper() for c in currencies]
        now = datetime.now(timezone.utc)
        cutoff = now + timedelta(hours=hours_ahead)

        upcoming = []
        for e in events:
            # Check impact
            impact = e.get("impact", "").lower()
            if impact != "high":
                continue

            # Check currency
            curr = e.get("country", "").upper()
            if curr not in currencies:
                continue

            # Parse time (Format: "2026-06-04T12:00:00-04:00" or similar ISO-8601)
            time_str = e.get("date", "")
            if not time_str:
                continue

            try:
                # ForexFactory feed uses standard ISO strings with offset, datetime.fromisoformat parses it
                event_dt = datetime.fromisoformat(time_str)
                # Ensure UTC comparison
                if event_dt.tzinfo is None:
                    event_dt = event_dt.replace(tzinfo=timezone.utc)
                else:
                    event_dt = event_dt.astimezone(timezone.utc)

                if now <= event_dt <= cutoff:
                    upcoming.append({
                        "time": event_dt.isoformat(),
                        "name": e.get("title", ""),
                        "impact": "High",
                        "currency": curr
                    })
            except Exception as ex:
                logger.error(f"Error parsing date {time_str} in calendar: {ex}")

        # Sort chronologically
        upcoming.sort(key=lambda x: x["time"])
        return upcoming

    def is_in_news_window(self, symbol: str, ts: Optional[float] = None, buffer_before: int = 30, buffer_after: int = 60) -> bool:
        """
        Checks if the given timestamp is within the high-impact news window for the currencies of the pair.
        ts defaults to current time.
        """
        events = self.get_raw_events()
        if not events:
            return False

        # Determine currencies
        symbol = symbol.upper()
        if symbol == "EURUSD":
            currencies = ["EUR", "USD"]
        elif symbol == "XAUUSD":
            currencies = ["USD"]  # Gold is driven by US news
        else:
            currencies = [symbol[:3], symbol[3:]]

        check_dt = datetime.fromtimestamp(ts, timezone.utc) if ts else datetime.now(timezone.utc)

        for e in events:
            if e.get("impact", "").lower() != "high":
                continue

            curr = e.get("country", "").upper()
            if curr not in currencies:
                continue

            time_str = e.get("date", "")
            if not time_str:
                continue

            try:
                event_dt = datetime.fromisoformat(time_str)
                if event_dt.tzinfo is None:
                    event_dt = event_dt.replace(tzinfo=timezone.utc)
                else:
                    event_dt = event_dt.astimezone(timezone.utc)

                window_start = event_dt - timedelta(minutes=buffer_before)
                window_end = event_dt + timedelta(minutes=buffer_after)

                if window_start <= check_dt <= window_end:
                    return True
            except Exception:
                continue

        return False
