"""Outreach test helpers: lane backfill and the Clay email-coverage export.

Records created before the lane field existed came from licences, so an empty ra_lane means new_opening:

    python -m src.gtm.outreach backfill-lane --dry-run
    python -m src.gtm.outreach backfill-lane

Accounts for the Clay work-email test: analysed (status ok), not disqualified, both lanes. Holds the published
business email we found ourselves, so Clay's verified own-domain hits can be compared with that baseline. Row-level
company data: the output folder is git-ignored.

    python -m src.gtm.outreach export-clay
"""
from __future__ import annotations

import argparse
import csv
import sys

from .crm import CRMError, calls_text, open_all, open_crm

PIPELINE = {"propertyName": "ra_sync_key", "operator": "HAS_PROPERTY"}
EXPORT_PROPS = ["name", "domain", "city", "address", "ra_lane", "ra_tier", "ra_fit_score", "ra_business_email",
                "ra_analysis_status", "ra_disqualified", "ra_sync_key"]


def backfill_lane(crm, dry_run: bool) -> dict:
    rows = crm.search_companies([[PIPELINE, {"propertyName": "ra_lane", "operator": "NOT_HAS_PROPERTY"}]],
                                ["name", "ra_lane"], 5000)
    counts = {"set": 0, "failed": 0}
    for r in rows:
        try:
            if not dry_run:
                crm.update_company(r["id"], {"ra_lane": "new_opening"})
            counts["set"] += 1
        except CRMError as e:
            counts["failed"] += 1
            print(f"  {r['id']}: {str(e)[:200]}")
    return counts


def export_clay(crm, path) -> dict:
    rows = crm.search_companies([[PIPELINE, {"propertyName": "ra_analysis_status", "operator": "EQ", "value": "ok"}]],
                                EXPORT_PROPS, 5000)
    keep = [r for r in rows if not (r["properties"].get("ra_disqualified") or "").strip()]
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = ["crm_id", "name", "domain", "city", "address", "lane", "tier", "fit_score", "published_email"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in keep:
            p = r["properties"]
            w.writerow([r["id"], p.get("name"), p.get("domain"), p.get("city"), p.get("address"),
                        p.get("ra_lane") or "new_opening", p.get("ra_tier"), p.get("ra_fit_score"),
                        p.get("ra_business_email")])
    by_lane: dict[str, list[int]] = {}
    for r in keep:
        lane = r["properties"].get("ra_lane") or "new_opening"
        n = by_lane.setdefault(lane, [0, 0])
        n[0] += 1
        n[1] += bool(r["properties"].get("ra_business_email"))
    return {"analysed": len(rows), "disqualified": len(rows) - len(keep),
            "exported": {k: f"{v[1]} of {v[0]} have a published email" for k, v in by_lane.items()}}


def main(argv: list[str] | None = None) -> int:
    from dotenv import load_dotenv
    from ..common.config import ROOT
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(prog="python -m src.gtm.outreach", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["backfill-lane", "export-clay"])
    ap.add_argument("--crms", help="backfill-lane: CRMs to update (default: CRMS setting)")
    ap.add_argument("--source", default="hubspot", help="export-clay: CRM to read (default hubspot)")
    ap.add_argument("--out", default=str(ROOT / "reports" / "outreach" / "clay_email_test.csv"))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.command == "backfill-lane":
        crms = open_all(a.crms)
        failed = 0
        for c in crms:
            counts = backfill_lane(c, a.dry_run)
            failed += counts["failed"]
            print(f"{c.name}: ra_lane=new_opening {'would be ' if a.dry_run else ''}set on {counts['set']}"
                  f"{', failed ' + str(counts['failed']) if counts['failed'] else ''}")
        print(calls_text(crms))
        return 1 if failed else 0
    from pathlib import Path
    crm = open_crm(a.source)
    print(f"{export_clay(crm, Path(a.out))} -> {a.out}; {calls_text([crm])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
