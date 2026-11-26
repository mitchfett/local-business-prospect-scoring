"""Step 1: discover candidate restaurants as Place IDs (free Text Search IDs-only SKU).

Usage:
    python -m src.discovery.discover --dry-run              # uses tests/fixtures/places, no network
    python -m src.discovery.discover --areas vancouver --queries "pizza restaurant"
"""
from __future__ import annotations

import argparse

from ..common.config import DB_PATH, ROOT, load_yaml
from ..common.db import connect, now_iso
from .places_client import CallBudgetExceeded, PlacesClient

FIXTURES = ROOT / "tests" / "fixtures" / "places"


def discover(client: PlacesClient, conn, areas: dict, queries: list[str], max_pages: int) -> dict:
    stats = {"calls": 0, "ids_seen": 0, "new_ids": 0}
    for area, spec in areas.items():
        for q in queries:
            token = None
            for _ in range(max_pages):
                data = client.search_text_ids(f"{q} in {area.replace('_', ' ')} BC", spec["rect"], token)
                stats["calls"] += 1
                for p in data.get("places", []):
                    stats["ids_seen"] += 1
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO google_places (place_id, discovered_in, discovered_query, first_seen)"
                        " VALUES (?,?,?,?)", (p["id"], area, q, now_iso()))
                    stats["new_ids"] += cur.rowcount
                conn.commit()
                token = data.get("nextPageToken")
                if not token:
                    break
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="use saved fixture responses; no API calls")
    ap.add_argument("--areas", nargs="*")
    ap.add_argument("--queries", nargs="*")
    args = ap.parse_args()

    settings = load_yaml("discovery")
    areas = {k: v for k, v in settings["areas"].items() if not args.areas or k in args.areas}
    queries = args.queries or settings["queries"]
    conn = connect(DB_PATH.with_name("dry_run.db") if args.dry_run else DB_PATH)  # never mix simulated data into the real DB
    client = PlacesClient(conn, fixtures_dir=FIXTURES if args.dry_run else None, settings=settings)
    try:
        stats = discover(client, conn, areas, queries, settings["max_pages_per_query"])
    except CallBudgetExceeded as e:
        print(f"STOPPED: {e}")
        return
    total = conn.execute("SELECT COUNT(*) FROM google_places").fetchone()[0]
    print(f"run {client.run_id} ({'DRY RUN' if args.dry_run else 'LIVE'}): {stats['calls']} Text Search calls, "
          f"{stats['ids_seen']} IDs returned, {stats['new_ids']} new; {total} unique Place IDs in database")


if __name__ == "__main__":
    main()
