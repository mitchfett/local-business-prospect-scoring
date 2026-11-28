"""Mobile performance of each restaurant's homepage via the PageSpeed Insights API (free).

Records the Lighthouse mobile performance score (0-100) and key load metrics. A slow site is NOT proof of a
poor ordering experience; this is a low-weight input to the digital-gap category.

Usage: python -m src.collection.pagespeed [--limit N] [--category seo]

--category seo records the Lighthouse SEO score (a basic technical checklist: title, meta description,
crawlability, status code, link text, mobile viewport) and the IDs of failed audits, to seo_lighthouse.json.
It is descriptive only and is not an input to the scoring model.
"""
from __future__ import annotations

import argparse
import json
import time
import uuid

import requests

from ..common.config import DATA_RAW, google_api_key
from ..common.db import connect, now_iso

API = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
METRICS = ("largest-contentful-paint", "total-blocking-time", "cumulative-layout-shift", "speed-index")


def run_one(session: requests.Session, key: str, url: str, category: str = "performance") -> tuple[int, dict]:
    r = session.get(API, params={"url": url, "strategy": "mobile", "category": category, "key": key}, timeout=120)
    if r.status_code != 200:
        return r.status_code, {"error": r.text[:300]}
    lh = r.json().get("lighthouseResult", {})
    audits = lh.get("audits", {})
    if category == "seo":
        score = (lh.get("categories", {}).get("seo", {}) or {}).get("score")
        refs = (lh.get("categories", {}).get("seo", {}) or {}).get("auditRefs", [])
        failed = [a["id"] for a in refs if a.get("weight", 0) > 0 and audits.get(a["id"], {}).get("score") == 0]
        return 200, {"url": url, "strategy": "mobile", "measured_at": now_iso(),
                     "seo_score": round(score * 100) if score is not None else None,
                     "failed_audits": failed, "lighthouse_version": lh.get("lighthouseVersion")}
    score = (lh.get("categories", {}).get("performance", {}) or {}).get("score")
    return 200, {
        "url": url, "strategy": "mobile", "measured_at": now_iso(),
        "performance_score": round(score * 100) if score is not None else None,
        "metrics": {m: audits.get(m, {}).get("displayValue") for m in METRICS},
        "lighthouse_version": lh.get("lighthouseVersion"),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--category", choices=["performance", "seo"], default="performance")
    args = ap.parse_args()
    fname = "pagespeed.json" if args.category == "performance" else "seo_lighthouse.json"
    conn, key, run_id = connect(), google_api_key(), uuid.uuid4().hex[:8]
    session = requests.Session()
    done = 0
    for summary_path in sorted((DATA_RAW / "websites").glob("*/summary.json")):
        out = summary_path.with_name(fname)
        s = json.loads(summary_path.read_text(encoding="utf-8"))
        if s.get("status") != "ok" or out.exists():
            continue
        if args.limit and done >= args.limit:
            break
        status, result = run_one(session, key, s["final_url"], args.category)
        conn.execute("INSERT INTO api_call_log (run_id, api, endpoint, sku_tier, request_summary, status_code, "
                     "result_count, dry_run, called_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (run_id, "pagespeed", "runPagespeed", "free", f"mobile {args.category} {s['final_url'][:200]}", status,
                      1 if status == 200 else 0, 0, now_iso()))
        conn.commit()
        if status == 200:
            out.write_text(json.dumps(result, indent=1), encoding="utf-8")
        print(f"  {s['member_id']:>3} HTTP {status} score={result.get('performance_score', result.get('seo_score'))}", flush=True)
        done += 1
        time.sleep(1)


if __name__ == "__main__":
    main()
