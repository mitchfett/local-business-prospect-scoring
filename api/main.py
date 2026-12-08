"""Restaurant analyzer API: the Project 2 analysis and the Project 1 scoring model behind one HTTP endpoint, for
Clay HTTP columns, the HubSpot sync and anything else that needs it.

    POST /analyze   {"url": "https://example-restaurant.com"}   header X-API-Key: <ANALYZER_API_KEY>
    GET  /health

Site-level failures (blocked by robots.txt, timed out, not a restaurant site) are normal results: they come back
as 200 with "status" set, so a Clay column or sync job records them instead of erroring. 4xx is kept for bad
requests: missing or wrong key, unsafe URL, too many requests.

Run locally:  ANALYZER_API_KEY=... uvicorn api.main:app --reload
"""
from __future__ import annotations

import hmac
import os
import threading
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from requests.adapters import Retry

from src.common.config import load_yaml
from src.common.netguard import GuardedAdapter, UnsafeURL, check_url
from src.live.analyze import LiveSession, Report, analyze, normalise_url
from src.live.score import live_score

HARD_LIMIT_S = float(os.environ.get("ANALYZE_HARD_LIMIT_S", 45))
RATE_PER_MIN = int(os.environ.get("ANALYZE_RATE_PER_MIN", 20))       # per API key
MAX_CONCURRENT = int(os.environ.get("ANALYZE_MAX_CONCURRENT", 3))     # analyses running at once
SCORING_MODEL = load_yaml("scoring").get("model_version", "unknown")

app = FastAPI(title="Restaurant analyzer", version="1.0.0",
              description="Signals and an opportunity score for a restaurant website, with evidence.")
_pool = ThreadPoolExecutor(max_workers=MAX_CONCURRENT)
_slots = threading.BoundedSemaphore(MAX_CONCURRENT)
_calls: dict[str, deque] = defaultdict(deque)
_calls_lock = threading.Lock()


class GuardedSession(LiveSession):
    """LiveSession whose every request and redirect hop must go to a public host."""

    def __init__(self):
        super().__init__()
        retry = Retry(total=1, connect=1, read=0, backoff_factor=0.5, status_forcelist=(429, 502, 503, 504),
                      allowed_methods=("GET",))
        self.mount("https://", GuardedAdapter(max_retries=retry))
        self.mount("http://", GuardedAdapter(max_retries=retry))


class AnalyzeRequest(BaseModel):
    url: str = Field(min_length=4, max_length=500, examples=["https://meneds.ca/"])


def require_key(x_api_key: str | None = Header(default=None)) -> str:
    expected = os.environ.get("ANALYZER_API_KEY")
    if not expected:
        raise HTTPException(503, "Server has no ANALYZER_API_KEY configured")
    if not x_api_key or not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(401, "Missing or wrong X-API-Key")
    return x_api_key


def rate_limit(key: str = Depends(require_key)) -> str:
    now = time.monotonic()
    with _calls_lock:
        q = _calls[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= RATE_PER_MIN:
            raise HTTPException(429, f"Limit is {RATE_PER_MIN} requests per minute", headers={"Retry-After": "60"})
        q.append(now)
    return key


def flatten(rep: Report, score: dict) -> dict:
    """One flat row for CRM fields and Clay columns. Signal states stay three-valued: found / not_found / unknown."""
    S = rep.signals

    def state(k):
        return S[k].status if k in S else "unknown"

    def val(k):
        return S[k].value if k in S and S[k].status == "found" else None

    first_ev = next((e["url"] for s in S.values() for e in s.evidence if e.get("url")), None)
    return {
        "fit_score": score["total"], "tier": score["tier"], "confidence": score["confidence"],
        "in_target_profile": score["gate"] != "fail",
        "ordering_setup": S["ordering_setup"].value if "ordering_setup" in S else None,
        "ordering_platform": val("ordering_platform"),
        "delivery_apps": val("delivery_marketplace_links"),
        "loyalty": state("loyalty_program"), "email_signup": state("email_signup"), "mobile_app": state("branded_app"),
        "locations_stated": int(val("location_count")) if val("location_count") else None,
        "sells_franchises": state("franchising"),
        "already_owner_customer": S["owner_customer"].value == "yes" if "owner_customer" in S else None,
        "evidence_url": first_ev,
        "business_email": val("business_email"),
    }


@app.get("/health")
def health() -> dict:
    return {"ok": True, "scoring_model": SCORING_MODEL}


@app.post("/analyze")
def analyze_site(req: AnalyzeRequest, _key: str = Depends(rate_limit)) -> dict:
    url = normalise_url(req.url)
    try:
        check_url(url)
    except UnsafeURL as e:
        raise HTTPException(400, f"URL not allowed: {e}") from None
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, "Busy with other analyses; retry shortly", headers={"Retry-After": "15"})
    t0 = time.monotonic()
    try:
        fut = _pool.submit(analyze, url, False, GuardedSession())
    except Exception:
        _slots.release()
        raise
    fut.add_done_callback(lambda _f: _slots.release())   # a timed-out analysis holds its slot until it really ends
    try:
        rep, _pages = fut.result(timeout=HARD_LIMIT_S)
    except FutureTimeout:
        return {"status": "timeout", "input_url": url, "seconds": round(time.monotonic() - t0, 1)}
    except UnsafeURL as e:                                # a redirect or sub-page pointed at a non-public host
        return {"status": "unsafe_redirect", "input_url": url, "detail": str(e),
                "seconds": round(time.monotonic() - t0, 1)}
    out = {"status": rep.status, "input_url": url, "final_url": rep.final_url, "site_name": rep.site_name,
           "seconds": rep.seconds, "scoring_model": SCORING_MODEL}
    if rep.status != "ok":
        return out
    score = live_score(rep)
    return {**out, "pages_read": rep.pages, "low_content": rep.low_content, "summary": flatten(rep, score),
            "score": score, "signals": rep.to_dict()["signals"]}
