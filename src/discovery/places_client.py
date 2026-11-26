"""Google Places API (New) client with cost controls.

Safeguards:
  * Field masks come only from config/discovery.yaml, so a call can never silently request a pricier SKU.
  * Hard per-run call caps per SKU (CallBudgetExceeded), independent of Google Cloud quotas.
  * Every call is written to api_call_log (the API key is never logged).
  * Offline mode: when `fixtures_dir` is set, responses are read from JSON files and no network call is made.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path

import requests

from ..common.config import google_api_key, load_yaml
from ..common.db import now_iso

BASE = "https://places.googleapis.com/v1"
TIER_TO_SKU = {
    "discovery_ids": "text_search_ids_only",
    "screen_pro": "details_pro",
    "shortlist_enterprise": "details_enterprise",
    "deep_atmosphere": "details_atmosphere",
}


class CallBudgetExceeded(RuntimeError):
    pass


class PlacesClient:
    def __init__(self, conn, fixtures_dir: Path | None = None, run_id: str | None = None,
                 caps: dict | None = None, settings: dict | None = None):
        self.conn = conn
        self.settings = settings or load_yaml("discovery")
        self.masks = self.settings["field_masks"]
        self.caps = caps or self.settings["call_caps"]
        self.fixtures_dir = Path(fixtures_dir) if fixtures_dir else None
        self.run_id = run_id or uuid.uuid4().hex[:8]
        self.counts = {sku: 0 for sku in self.caps}
        self._key = None if self.fixtures_dir else google_api_key()
        self.session = requests.Session()
        self.min_interval = 0.2   # max ~300 calls/minute
        self._last_call = 0.0

    # ---- public API -------------------------------------------------------------------------
    def search_text_ids(self, text_query: str, rect: list[float], page_token: str | None = None) -> dict:
        """Text Search returning Place IDs only (free SKU). rect = [south, west, north, east]."""
        body = {
            "textQuery": text_query,
            "includedType": "restaurant",
            "pageSize": 20,
            "regionCode": "CA",
            "locationRestriction": {"rectangle": {
                "low": {"latitude": rect[0], "longitude": rect[1]},
                "high": {"latitude": rect[2], "longitude": rect[3]},
            }},
        }
        if page_token:
            body["pageToken"] = page_token
        return self._call("POST", f"{BASE}/places:searchText", "discovery_ids", body=body,
                          summary=f"searchText q='{text_query}' page={'next' if page_token else 1}")

    def find_place_ids(self, text_query: str, rect: list[float], max_results: int = 3) -> dict:
        """Free IDs-only Text Search without a type filter (for matching a named business, e.g. from a licence)."""
        body = {
            "textQuery": text_query, "pageSize": max_results, "regionCode": "CA",
            "locationBias": {"rectangle": {
                "low": {"latitude": rect[0], "longitude": rect[1]},
                "high": {"latitude": rect[2], "longitude": rect[3]},
            }},
        }
        return self._call("POST", f"{BASE}/places:searchText", "discovery_ids", body=body,
                          summary=f"searchText match q='{text_query[:80]}'")

    def get_place(self, place_id: str, tier: str) -> dict:
        if tier == "discovery_ids":
            raise ValueError("get_place needs a details tier")
        return self._call("GET", f"{BASE}/places/{place_id}", tier, summary=f"getPlace {place_id} tier={tier}")

    # ---- internals --------------------------------------------------------------------------
    def _call(self, method: str, url: str, tier: str, body: dict | None = None, summary: str = "") -> dict:
        sku = TIER_TO_SKU[tier]
        if self.counts[sku] >= self.caps[sku]:
            raise CallBudgetExceeded(f"{sku} cap of {self.caps[sku]} reached for run {self.run_id}")
        self.counts[sku] += 1
        mask = self.masks[tier]

        if self.fixtures_dir:
            data, status = self._fixture(url, body), 200
        else:
            headers = {"X-Goog-Api-Key": self._key, "X-Goog-FieldMask": mask, "Content-Type": "application/json"}
            for attempt in range(4):
                # Pace calls to stay under Google's per-minute limits (separate from the monthly free allowance).
                wait = self.min_interval - (time.monotonic() - self._last_call)
                if wait > 0:
                    time.sleep(wait)
                resp = self.session.request(method, url, headers=headers, json=body, timeout=30)
                self._last_call = time.monotonic()
                status = resp.status_code
                data = resp.json() if resp.content else {}
                if status != 429:
                    break
                self._log(url, sku, summary + f" [429 retry {attempt + 1}]", status, 0)
                time.sleep(65)  # per-minute quota: wait for the window to reset
        result_count = len(data.get("places", [])) if "places" in data else (1 if data.get("id") else 0)
        self._log(url, sku, summary, status, result_count)
        if status != 200:
            raise RuntimeError(f"Places API returned HTTP {status}: {str(data)[:300]}")
        return data

    def _log(self, url: str, sku: str, summary: str, status: int, result_count: int) -> None:
        self.conn.execute(
            "INSERT INTO api_call_log (run_id, api, endpoint, sku_tier, request_summary, status_code, result_count,"
            " dry_run, called_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (self.run_id, "places", url.split("/v1/")[-1].split("/")[0], sku, summary[:300], status, result_count,
             1 if self.fixtures_dir else 0, now_iso()))
        self.conn.commit()

    def _fixture(self, url: str, body: dict | None) -> dict:
        """Fixture file name = sha1 of the request, or a fallback per endpoint type."""
        key = hashlib.sha1(json.dumps({"url": url, "body": body}, sort_keys=True).encode()).hexdigest()[:12]
        for name in (f"{key}.json", _fallback_name(url, body)):
            p = self.fixtures_dir / name
            if p.exists():
                return json.loads(p.read_text(encoding="utf-8"))
        return {}


def _fallback_name(url: str, body: dict | None) -> str:
    if url.endswith(":searchText"):
        page = "p2" if body and body.get("pageToken") else "p1"
        return f"searchText_{page}.json"
    return f"place_{url.rsplit('/', 1)[-1]}.json"
