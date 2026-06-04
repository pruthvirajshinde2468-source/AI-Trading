"""
News Awareness Detector / Pauser

This module implements NewsAwarenessDetector, which pulls the ForexFactory weekly
economic calendar, caches it, and checks if the current time falls within high-impact news windows.
"""

import os
import json
import time
import urllib.request
from datetime import datetime, timedelta, timezone
import pandas as pd
from loguru import logger

CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
CACHE_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "ff_calendar_thisweek.json")


class NewsAwarenessDetector:
    """
    Blocks setups during high-impact news events.
    """

    def __init__(self, cache_ttl_seconds: int = 21600):
        self.cache_ttl = cache_ttl_seconds
        self._ensure_data_dir()

    def _ensure_data_dir(self):
        os.makedirs(os.path.dirname(CACHE_FILE), exist_ok=True)

    def _fetch_calendar_from_web(self) -> list:
        """
        Fetches the weekly economic calendar from ForexFactory.
        """
        logger.info(f"Fetching economic calendar from {CALENDAR_URL}...")
        try:
            req = urllib.request.Request(
                CALENDAR_URL,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            )
            with urllib.request.urlopen(req, timeout=15) as response:
                content = response.read().decode("utf-8")
                events = json.loads(content)
                
                # Save to cache
                with open(CACHE_FILE, "w", encoding="utf-8") as f:
                    f.write(content)
                
                return events
        except Exception as e:
            logger.error(f"Failed to fetch economic calendar from web: {e}")
            return []

    def load_events(self) -> list:
        """
        Loads economic events from local cache, or fetches from web if cached data is stale or missing.
        """
        # If cache file exists and is fresh
        if os.path.exists(CACHE_FILE):
            mtime = os.path.getmtime(CACHE_FILE)
            if time.time() - mtime < self.cache_ttl:
                try:
                    with open(CACHE_FILE, "r", encoding="utf-8") as f:
                        return json.load(f)
                except Exception as e:
                    logger.error(f"Error reading calendar cache file: {e}")

        # Fetch new data
        events = self._fetch_calendar_from_web()
        if not events and os.path.exists(CACHE_FILE):
            # Fallback to expired cache if fetch fails
            logger.warning("Web fetch failed. Falling back to expired local calendar cache.")
            try:
                with open(CACHE_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"Failed to read backup cache: {e}")
        return events

    def get_currencies_for_symbol(self, symbol: str) -> list[str]:
        """
        Returns relevant currencies for a trading symbol.
        """
        symbol_upper = symbol.upper()
        currencies = []
        if "USD" in symbol_upper:
            currencies.append("USD")
        if "EUR" in symbol_upper:
            currencies.append("EUR")
        if "XAU" in symbol_upper:
            # Gold is highly sensitive to USD high impact news
            if "USD" not in currencies:
                currencies.append("USD")
        return currencies

    def is_in_news_window(self, symbol: str, ts: datetime) -> bool:
        """
        Checks if the timestamp falls within 30 mins before to 60 mins after a high-impact news event.
        ts should be a timezone-aware datetime in UTC, or naive representing UTC.
        """
        if not ts.tzinfo:
            ts = ts.replace(tzinfo=timezone.utc)

        events = self.load_events()
        currencies = self.get_currencies_for_symbol(symbol)

        for event in events:
            # Safe parsing
            impact = event.get("impact")
            country = event.get("country")
            event_date_str = event.get("date")

            if not impact or not country or not event_date_str:
                continue

            # Filter to High impact events for relevant currencies
            if impact.strip().lower() != "high":
                continue

            if country.strip().upper() not in currencies:
                continue

            try:
                # Parse event date (can be ISO 8601 or other formats, using pandas for safety)
                event_dt = pd.to_datetime(event_date_str)
                if not event_dt.tzinfo:
                    event_dt = event_dt.tz_localize(timezone.utc)
                else:
                    event_dt = event_dt.tz_convert(timezone.utc)

                # Check if ts is in the window: [event_dt - 30 mins, event_dt + 60 mins]
                window_start = event_dt - timedelta(minutes=30)
                window_end = event_dt + timedelta(minutes=60)

                if window_start <= ts <= window_end:
                    logger.warning(
                        f"Blocked by news event: {event.get('title')} ({country}) "
                        f"at {event_dt.isoformat()}. Current time {ts.isoformat()} is inside the pause window."
                    )
                    return True
            except Exception as e:
                logger.error(f"Error parsing date or checking window for event {event}: {e}")
                continue

        return False

    def get_upcoming_events(self, currencies: list[str], max_hours: int = 24) -> list:
        """
        Returns a list of high impact economic events affecting the currencies in the next max_hours.
        """
        events = self.load_events()
        upcoming = []
        now = datetime.now(timezone.utc)
        limit = now + timedelta(hours=max_hours)

        for event in events:
            impact = event.get("impact")
            country = event.get("country")
            event_date_str = event.get("date")

            if not impact or not country or not event_date_str:
                continue

            if impact.strip().lower() != "high":
                continue

            if country.strip().upper() not in currencies:
                continue

            try:
                event_dt = pd.to_datetime(event_date_str)
                if not event_dt.tzinfo:
                    event_dt = event_dt.tz_localize(timezone.utc)
                else:
                    event_dt = event_dt.tz_convert(timezone.utc)

                if now <= event_dt <= limit:
                    upcoming.append({
                        "title": event.get("title", "Unknown Event"),
                        "country": country,
                        "date": event_dt,
                        "impact": impact
                    })
            except Exception as e:
                logger.error(f"Error parsing date for event {event}: {e}")
                continue

        # Sort by date
        upcoming.sort(key=lambda x: x["date"])
        return upcoming
