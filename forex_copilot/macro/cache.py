import os
import json
import time
from typing import Any, Optional, Tuple

class MacroCache:
    """
    File-based JSON cache for macro data.
    Stores data with a TTL, allowing fallback to stale data when APIs are down.
    """
    def __init__(self, cache_dir: str = "data/macro_cache"):
        self.cache_dir = cache_dir
        os.makedirs(self.cache_dir, exist_ok=True)

    def _get_path(self, key: str) -> str:
        # Simple key to filename mapping. Replace unsafe characters.
        safe_key = "".join(c for c in key if c.isalnum() or c in ("_", "-")).rstrip()
        return os.path.join(self.cache_dir, f"{safe_key}.json")

    def get(self, key: str, ttl_seconds: int) -> Tuple[Optional[Any], bool]:
        """
        Retrieve data from cache.
        Returns a tuple: (cached_data, is_stale)
        If cached data does not exist, returns (None, True).
        """
        path = self._get_path(key)
        if not os.path.exists(path):
            return None, True

        try:
            with open(path, "r", encoding="utf-8") as f:
                entry = json.load(f)
            
            data = entry.get("data")
            timestamp = entry.get("timestamp", 0.0)
            
            age = time.time() - timestamp
            is_stale = age >= ttl_seconds
            return data, is_stale
        except Exception:
            return None, True

    def set(self, key: str, data: Any) -> None:
        """
        Save data to cache with current timestamp.
        """
        path = self._get_path(key)
        entry = {
            "data": data,
            "timestamp": time.time()
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(entry, f, indent=4)
        except Exception:
            pass
