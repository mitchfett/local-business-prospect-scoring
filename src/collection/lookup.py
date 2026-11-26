"""Find website candidates for sample members (Place Details Enterprise, shortlist only).

Established members: Details Enterprise on the selected Place ID.
New openings: free IDs-only Text Search for "<name> <address> <city> BC", then Details Enterprise on the top
results until one matches the licence's civic address (or, when the licence has no address, the name).

Google's websiteUri is used only to reach the restaurant's own site. The cached response stays in google_cache
(purged after 30 days); the stored website is whatever the restaurant's own site reports once fetched.

Usage: python -m src.collection.lookup [--dry-run]
"""
from __future__ import annotations

import argparse
import json

from ..common.config import DB_PATH, ROOT, load_yaml
from ..common.db import connect, now_iso
from ..common.normalize import norm_address, norm_name
from ..discovery.places_client import CallBudgetExceeded, PlacesClient
from ..licences.new_openings import display_name

FIXTURES = ROOT / "tests" / "fixtures" / "places"
METRO_RECT = [49.00, -123.32, 49.40, -122.40]
CITY_LABEL = {"vancouver": "Vancouver", "coquitlam": "Coquitlam", "new_westminster": "New Westminster",
              "maple_ridge": "Maple Ridge", "port_moody": "Port Moody"}


def _cache(conn, pid: str, place: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO google_cache (place_id, tier, payload_json, fetched_at) VALUES (?,?,?,?)",
                 (pid, "shortlist_enterprise", json.dumps(place), now_iso()))


def match_licence(client: PlacesClient, conn, member_id: int, lic) -> str:
    name = display_name(lic["trade_name"] or lic["name"] or "")
    query = " ".join(x for x in (name, lic["address"] or "", CITY_LABEL.get(lic["city"], ""), "BC") if x)
    ids = [p["id"] for p in client.find_place_ids(query, METRO_RECT).get("places", [])]
    want_addr, want_name = norm_address(lic["address"]), norm_name(name)
    for pid in ids[:2]:  # at most 2 Enterprise lookups per licence
        place = client.get_place(pid, "shortlist_enterprise")
        got_addr = norm_address(place.get("formattedAddress"))
        got_name = norm_name((place.get("displayName") or {}).get("text"))
        if want_addr and got_addr and got_addr.split()[0] == want_addr.split()[0] and \
                got_addr.split()[1:2] == want_addr.split()[1:2]:
            status = "matched_address"
        elif not want_addr and want_name and (want_name in got_name or got_name in want_name):
            status = "matched_name_only"
        else:
            continue
        conn.execute("INSERT OR IGNORE INTO google_places (place_id, discovered_in, discovered_query, first_seen, "
                     "screen_status) VALUES (?,?,?,?, 'pass')", (pid, lic["city"], "licence match", now_iso()))
        _cache(conn, pid, place)
        conn.execute("UPDATE sample_members SET place_id=?, match_status=? WHERE member_id=?", (pid, status, member_id))
        return status
    conn.execute("UPDATE sample_members SET match_status='no_match' WHERE member_id=?", (member_id,))
    return "no_match"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    conn = connect(DB_PATH.with_name("dry_run.db") if args.dry_run else DB_PATH)
    client = PlacesClient(conn, fixtures_dir=FIXTURES if args.dry_run else None, settings=load_yaml("discovery"))
    tally: dict[str, int] = {}
    try:
        for m in conn.execute("SELECT member_id, place_id FROM sample_members WHERE lane='established' AND "
                              "place_id NOT IN (SELECT place_id FROM google_cache WHERE tier='shortlist_enterprise')"
                              ).fetchall():
            place = client.get_place(m["place_id"], "shortlist_enterprise")
            _cache(conn, m["place_id"], place)
            k = "established_with_website" if place.get("websiteUri") else "established_no_website"
            tally[k] = tally.get(k, 0) + 1
            conn.commit()
        for m in conn.execute("SELECT s.member_id, l.* FROM sample_members s JOIN licence_records l ON "
                              "l.record_id=s.licence_record_id WHERE s.lane='new_opening' AND s.match_status IS NULL"
                              ).fetchall():
            st = match_licence(client, conn, m["member_id"], m)
            tally[f"new_{st}"] = tally.get(f"new_{st}", 0) + 1
            conn.commit()
    except CallBudgetExceeded as e:
        print(f"STOPPED: {e}")
    print(f"run {client.run_id}: {tally}")


if __name__ == "__main__":
    main()
