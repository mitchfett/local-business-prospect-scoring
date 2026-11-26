"""Build the human verification sheet for the top-ranked prospects.

One row per prospect with the score, what drove it, the evidence (excerpt + URL), the unknowns, and blank
columns for the analyst's verdict. The analyst checks each claim against the restaurant's own site and records
agree / disagree / corrected value. Results feed back via data/manual/verification_results.csv.

Usage: python -m src.reporting.verification_sheet [--top 20]
"""
from __future__ import annotations

import argparse
import csv
import json

from ..common.config import DATA_PROCESSED
from ..common.db import connect

CHECK_KEYS = ("ordering_setup", "ordering_platform", "delivery_marketplace_links", "loyalty_program",
              "email_capture", "location_count", "ownership_model")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()
    conn = connect()
    rows = conn.execute(
        "SELECT b.business_id, b.name, b.lane, b.municipality, b.website, s.total, s.confidence, s.explanation "
        "FROM scores s JOIN businesses b USING(business_id) ORDER BY s.total DESC LIMIT ?", (a.top,)).fetchall()
    out = DATA_PROCESSED / "verification_sheet.csv"
    with open(out, "w", newline="", encoding="utf-8-sig") as f:   # utf-8-sig opens cleanly in Excel
        w = csv.writer(f)
        w.writerow(["rank", "business_id", "name", "lane", "area", "website", "score", "confidence", "signal",
                    "recorded_value", "evidence_status", "evidence_excerpt", "unknowns",
                    "YOUR_VERDICT (agree/disagree/corrected)", "YOUR_CORRECTED_VALUE", "YOUR_NOTE"])
        for rank, r in enumerate(rows, 1):
            unknowns = "; ".join(json.loads(r["explanation"])["unknowns"])
            for k in CHECK_KEYS:
                sg = conn.execute("SELECT value, evidence_status, excerpt FROM signals WHERE business_id=? AND "
                                  "signal_key=? LIMIT 1", (r["business_id"], k)).fetchone()
                if not sg:
                    continue
                w.writerow([rank, r["business_id"], r["name"], r["lane"], r["municipality"], r["website"] or "",
                            r["total"], r["confidence"], k, sg["value"], sg["evidence_status"], sg["excerpt"] or "",
                            unknowns if k == "ordering_setup" else "", "", "", ""])
    print(f"verification sheet for top {len(rows)} -> {out}")


if __name__ == "__main__":
    main()
