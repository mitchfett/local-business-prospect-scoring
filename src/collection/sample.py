"""Select the working research sample (reproducible: fixed seed, every choice recorded with its reason).

Established lane (~60):
  * groups: non-chain brands with >= 3 locations found (one representative place each)
  * singles: random, stratified ~40% City of Vancouver / ~60% rest of Metro, drawn only from places found
    by cuisine-specific (takeout-heavy) searches
New-opening lane (~18): random from data/processed/new_opening_candidates.csv, stratified by city.

Usage: python -m src.collection.sample [--groups 15 --singles 45 --new 18]
"""
from __future__ import annotations

import argparse
import csv
import json
import random
from collections import defaultdict

from ..common.config import DATA_PROCESSED, load_yaml
from ..common.db import connect, now_iso
from ..discovery.brands import brand_key

SEED = 20261125
NEW_BY_CITY = {"vancouver": 10, "coquitlam": 3, "new_westminster": 2, "maple_ridge": 2, "port_moody": 1}


def select(conn, n_groups: int, n_singles: int, n_new: int) -> dict:
    rng = random.Random(SEED)
    areas = load_yaml("discovery")["areas"]
    if conn.execute("SELECT COUNT(*) FROM sample_members").fetchone()[0]:
        raise SystemExit("sample already selected; delete sample_members rows first to reselect")

    rows = conn.execute(
        "SELECT g.place_id, g.discovered_in, g.discovered_query, c.payload_json FROM google_places g "
        "JOIN google_cache c ON c.place_id=g.place_id AND c.tier='screen_pro' WHERE g.screen_status='pass' "
        "ORDER BY g.place_id").fetchall()
    brands: dict[str, list] = defaultdict(list)
    for pid, area, query, payload in rows:
        name = (json.loads(payload).get("displayName") or {}).get("text", "")
        brands[brand_key(name)].append((pid, area, query))

    now = now_iso()
    ins = ("INSERT INTO sample_members (lane, member_type, place_id, licence_record_id, brand_key, "
           "group_locations_found, segment, area, selection_reason, selected_at) VALUES (?,?,?,?,?,?,?,?,?,?)")

    # Groups: largest first (counts are lower bounds), ties broken by the seeded shuffle.
    group_keys = [k for k, v in brands.items() if len(v) >= 3]
    rng.shuffle(group_keys)
    group_keys.sort(key=lambda k: -len(brands[k]))
    for k in group_keys[:n_groups]:
        pid, area, _ = sorted(brands[k])[0]
        conn.execute(ins, ("established", "group", pid, None, k, len(brands[k]), areas[area]["segment"], area,
                           f"group: {len(brands[k])} locations found (>=3)", now))

    # Singles: stratified random from cuisine-specific searches.
    singles = {"vancouver": [], "metro": []}
    for k, v in brands.items():
        if len(v) == 1 and v[0][2] != "restaurant":
            pid, area, q = v[0]
            singles[areas[area]["segment"]].append((pid, area, q, k))
    n_van = round(n_singles * 0.4)
    for seg, n in (("vancouver", n_van), ("metro", n_singles - n_van)):
        pool = sorted(singles[seg])
        for pid, area, q, k in rng.sample(pool, min(n, len(pool))):
            conn.execute(ins, ("established", "single", pid, None, k, 1, seg, area,
                               f"single: random stratified ({seg}), found by '{q}'", now))

    # New openings: stratified by city.
    with open(DATA_PROCESSED / "new_opening_candidates.csv", encoding="utf-8") as f:
        cands = list(csv.DictReader(f))
    by_city = defaultdict(list)
    for c in cands:
        by_city[c["city"]].append(c)
    quota = dict(NEW_BY_CITY)
    scale = n_new / sum(quota.values())
    for city, n in quota.items():
        pool = sorted(by_city.get(city, []), key=lambda c: c["licence_id"] or c["display_name"])
        for c in rng.sample(pool, min(round(n * scale), len(pool))):
            rid = (c["record_id"],)
            seg = "vancouver" if city == "vancouver" else "metro"
            conn.execute(ins, ("new_opening", "single", None, rid[0] if rid else None, None, None, seg, city,
                               f"new opening: random from {city} candidates ({c['rule']})", now))
    conn.commit()
    return dict(conn.execute("SELECT lane || '/' || member_type, COUNT(*) FROM sample_members GROUP BY 1").fetchall())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups", type=int, default=15)
    ap.add_argument("--singles", type=int, default=45)
    ap.add_argument("--new", type=int, default=18)
    a = ap.parse_args()
    print(select(connect(), a.groups, a.singles, a.new))


if __name__ == "__main__":
    main()
