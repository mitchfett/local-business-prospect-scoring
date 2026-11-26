"""Step 2: screen discovered Place IDs with Place Details Pro.

Fails: not operational, not a restaurant type, or a known national chain/franchise.
The Google response is kept only in google_cache (temporary). This project's decision
(pass/fail + reason) is stored in google_places.

Usage:
    python -m src.discovery.screen --dry-run
    python -m src.discovery.screen --limit 100
"""
from __future__ import annotations

import argparse
import json
import re

from ..common.config import DB_PATH, ROOT, load_yaml
from ..common.db import connect, now_iso
from .places_client import CallBudgetExceeded, PlacesClient

FIXTURES = ROOT / "tests" / "fixtures" / "places"


def _words(s: str) -> str:
    return " " + re.sub(r"[^a-z0-9&]+", " ", (s or "").lower().replace("'", "")).strip() + " "


def chain_match(name: str, chains: list[str]) -> str | None:
    """Return the chain if the business name starts with the chain name as whole words."""
    n = _words(name)
    for c in chains:
        if n.startswith(_words(c)):
            return c
    return None


def decide(place: dict, restaurant_types: set[str], chains: list[str]) -> tuple[str, str]:
    status = place.get("businessStatus")
    if status and status != "OPERATIONAL":
        return "fail", f"status:{status.lower()}"
    types = set(place.get("types", [])) | {place.get("primaryType")}
    if not types & restaurant_types:
        return "fail", f"not_restaurant:{place.get('primaryType')}"
    name = (place.get("displayName") or {}).get("text", "")
    chain = chain_match(name, chains)
    if chain:
        return "fail", f"chain:{chain}"
    if not status:
        return "review", "status_unknown"
    return "pass", ""


def screen(client: PlacesClient, conn, limit: int | None, restaurant_types: set[str], chains: list[str],
           random_sample: bool = False) -> dict:
    order = "RANDOM()" if random_sample else "first_seen"
    ids = [r[0] for r in conn.execute(
        f"SELECT place_id FROM google_places WHERE screen_status='unscreened' ORDER BY {order}"
        + (f" LIMIT {int(limit)}" if limit else ""))]
    tally: dict[str, int] = {}
    for pid in ids:
        place = client.get_place(pid, "screen_pro")
        if not place:
            continue
        conn.execute("INSERT OR REPLACE INTO google_cache (place_id, tier, payload_json, fetched_at) VALUES (?,?,?,?)",
                     (pid, "screen_pro", json.dumps(place), now_iso()))
        status, reason = decide(place, restaurant_types, chains)
        conn.execute("UPDATE google_places SET screen_status=?, screen_reason=?, screened_at=? WHERE place_id=?",
                     (status, reason, now_iso(), pid))
        conn.commit()
        key = status if status != "fail" else reason.split(":")[0]
        tally[key] = tally.get(key, 0) + 1
    return tally


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--random", action="store_true", help="screen a random sample instead of discovery order")
    args = ap.parse_args()
    settings = load_yaml("discovery")
    chains = load_yaml("chains")["chains"]
    conn = connect(DB_PATH.with_name("dry_run.db") if args.dry_run else DB_PATH)  # never mix simulated data into the real DB
    client = PlacesClient(conn, fixtures_dir=FIXTURES if args.dry_run else None, settings=settings)
    try:
        tally = screen(client, conn, args.limit, set(settings["screening"]["restaurant_types"]), chains,
                       random_sample=args.random)
    except CallBudgetExceeded as e:
        print(f"STOPPED: {e}")
        return
    print(f"run {client.run_id} ({'DRY RUN' if args.dry_run else 'LIVE'}): {tally}")


if __name__ == "__main__":
    main()
