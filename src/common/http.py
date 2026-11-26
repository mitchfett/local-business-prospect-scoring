"""A polite HTTP session for public sources: identifies itself generically, retries transient errors, rate-limits."""
from __future__ import annotations

import time

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

USER_AGENT = "RestaurantProspectResearch/0.1 (portfolio research project; non-commercial)"


class PoliteSession(requests.Session):
    def __init__(self, min_interval: float = 1.0):
        super().__init__()
        self.headers["User-Agent"] = USER_AGENT
        retry = Retry(total=3, backoff_factor=2, status_forcelist=(429, 500, 502, 503, 504),
                      allowed_methods=("GET", "POST"))
        self.mount("https://", HTTPAdapter(max_retries=retry))
        self.mount("http://", HTTPAdapter(max_retries=retry))
        self.min_interval = min_interval
        self._last = 0.0

    def request(self, *args, **kwargs):
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        kwargs.setdefault("timeout", 60)
        try:
            return super().request(*args, **kwargs)
        finally:
            self._last = time.monotonic()
