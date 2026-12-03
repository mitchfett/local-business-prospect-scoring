"""Weekly job: new restaurant licences -> website found and checked -> analysed and scored -> HubSpot.

    python -m src.gtm.pipeline --dry-run          # everything except the HubSpot writes
    python -m src.gtm.pipeline                    # default: licences from the last 45 days, up to 40 new ones
    python -m src.gtm.pipeline --queue            # companies given a website in HubSpot since the last run

Stateless, so it can run as a Railway cron job with no disk: licences are fetched into an in-memory database each
run, and HubSpot's unique ra_sync_key ('licence:<record id>') is what stops a licence being added twice.

Only cities that publish licence dates are used (see src/licences/new_openings.py). A licence without a trade
name is skipped when its legal name doesn't look like a company: those can be a sole proprietor's own name.
"""
from __future__ import annotations

import argparse
import re
import sys
import uuid
from datetime import date, datetime, timedelta, timezone

from dotenv import load_dotenv

from ..collection.websites import SiteCollector
from ..common.config import ROOT, load_yaml
from ..common.db import connect
from ..licences.new_openings import candidates
from ..licences.run import run as fetch_licences
from .domains import CITY_LABEL, find_website
from .hubspot import HubSpot, HubSpotError
from .sync import analyze_url, log_conn, upsert

DATED_CITIES = ["vancouver", "coquitlam", "new_westminster", "port_moody", "maple_ridge"]
CORPORATE = re.compile(r"\b(ltd|inc|corp|corporation|limited|llp|co)\b\.?|\d{6,}", re.I)


def needs_website_result(r: dict, tried: list) -> dict:
    """An analyzer-shaped result for a licence whose website couldn't be confirmed."""
    guesses = ", ".join(d for d, _ in tried) or "none (name too generic to guess)"
    return {"status": "needs_website", "scoring_model": None,
            "note": (f"Found from {CITY_LABEL.get(r['city'], r['city']).title()} business licence {r['licence_id']} "
                     f"({r['rule']}). No website confirmed; domains tried: {guesses}. "
                     "Add the restaurant's website in the Company domain field and the next run will analyse it.")}


def process(hs: HubSpot, r: dict, fetch, dry_run: bool) -> dict:
    lic, name = r["record_id"], r["display_name"]
    if not r.get("trade_name") and not CORPORATE.search(r.get("name") or ""):
        return {"licence": lic, "outcome": "skipped_possible_personal_name"}
    if hs.get_company_by("ra_sync_key", f"licence:{lic}", ["ra_analysis_status"]):
        return {"licence": lic, "outcome": "already_in_hubspot"}
    city = CITY_LABEL.get(r["city"], r["city"]).title()
    site = find_website(name, r["city"], r.get("address"), fetch)
    extra = {"address": r.get("address")}
    if site["url"]:
        result = analyze_url(site["url"])
        out = upsert(hs, result, licence_id=lic, name=name, city=city, extra=extra, dry_run=dry_run)
        return {"licence": lic, "outcome": f"website_{result['status']}", "url": site["url"], "why": site["reason"],
                "fit": (result.get("summary") or {}).get("fit_score"), **out}
    result = needs_website_result(r, site["tried"])
    out = upsert(hs, result, licence_id=lic, name=name, city=city,
                 extra={**extra, "description": result["note"]}, dry_run=dry_run)
    return {"licence": lic, "outcome": "needs_website", **out}


QUEUE_FILTERS = [
    # a licence record that was waiting for a website, and someone has now added one
    [{"propertyName": "ra_analysis_status", "operator": "EQ", "value": "needs_website"},
     {"propertyName": "domain", "operator": "HAS_PROPERTY"}],
    # a company a rep added by hand with a domain, never analysed
    [{"propertyName": "ra_analysis_status", "operator": "NOT_HAS_PROPERTY"},
     {"propertyName": "domain", "operator": "HAS_PROPERTY"}],
]


def run_queue(hs: HubSpot, limit: int, dry_run: bool) -> dict:
    """Analyse companies that have a website in HubSpot but no analysis yet."""
    todo = hs.search_companies(QUEUE_FILTERS, ["name", "domain", "ra_licence_id", "ra_analysis_status"], limit)
    counts: dict[str, int] = {}
    for c in todo:
        p = c["properties"]
        result = analyze_url("https://" + p["domain"])
        try:
            out = upsert(hs, result, licence_id=p.get("ra_licence_id") or None, dry_run=dry_run)
            key = f"analysed_{result['status']}"
        except (HubSpotError, ValueError) as e:
            out, key = {"error": str(e)}, "failed"
        counts[key] = counts.get(key, 0) + 1
        print(f"  queue {p.get('name') or p['domain']:<34} {p['domain']:<28} {result['status']:<20} "
              f"{(result.get('summary') or {}).get('fit_score') or ''} {out.get('error') or ''}")
    return counts


def main(argv=None) -> int:
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--queue", action="store_true",
                    help="only analyse companies given a website in HubSpot (the frequent job); skip licences")
    ap.add_argument("--since", default=(date.today() - timedelta(days=45)).isoformat())
    ap.add_argument("--limit", type=int, default=40, help="max new licences (or queued companies) per run")
    ap.add_argument("--cities", nargs="*", default=DATED_CITIES)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    if a.queue:
        hs = HubSpot()
        counts = run_queue(hs, a.limit, a.dry_run)
        print(f"queue{' (dry run)' if a.dry_run else ''}: {counts or 'nothing waiting'}; {hs.calls} HubSpot calls")
        return 1 if counts.get("failed") else 0

    hs, run_id, log = HubSpot(), uuid.uuid4().hex[:12], log_conn()     # fail on a missing token before the download
    conn = connect(":memory:")
    health = fetch_licences(a.cities, conn, snapshot=False)
    for h in health:
        print(f"licences {h['city']:<16} {h['status']:<6} rows={h.get('rows', '-')} {h.get('detail', '')}")
    if all(h["status"] == "ERROR" for h in health):
        print("every licence source failed; stopping")
        return 2
    cands = candidates(conn, a.since, load_yaml("chains")["chains"])
    print(f"{len(cands)} new-opening candidates since {a.since}")

    from api.main import GuardedSession
    fetch = SiteCollector(GuardedSession(), {}).fetch
    counts: dict[str, int] = {}
    processed = 0
    for r in cands:
        if processed >= a.limit:
            counts["deferred_to_next_run"] = counts.get("deferred_to_next_run", 0) + 1
            continue
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            res = process(hs, r, fetch, a.dry_run)
        except (HubSpotError, ValueError) as e:
            res = {"licence": r["record_id"], "outcome": "failed", "error": str(e)}
        counts[res["outcome"]] = counts.get(res["outcome"], 0) + 1
        if res["outcome"] not in ("already_in_hubspot", "skipped_possible_personal_name"):
            processed += 1
            print(f"  {res['licence']:<24} {r['display_name'][:32]:<32} {res['outcome']:<18} "
                  f"{res.get('url') or ''} {res.get('fit') or ''} {res.get('error') or ''}")
        log.execute("INSERT INTO sync_log VALUES (?,?,?,?,?,?,?,?)",
                    (run_id, at, res["licence"], res.get("action", res["outcome"]), res.get("hubspot_id"),
                     "dry_run" if a.dry_run else ("error" if res["outcome"] == "failed" else "ok"),
                     res["outcome"], res.get("error")))
        log.commit()
    print(f"run {run_id}{' (dry run)' if a.dry_run else ''}: {counts}; {hs.calls} HubSpot calls")
    return 1 if counts.get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
