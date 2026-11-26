"""Group screened places into brands to find multi-location restaurant groups.

Brand key = the place name with location suffixes removed ("Zenshi - Metrotown" -> "zenshi"), normalised.
Location counts are a LOWER BOUND: they only count locations this project's searches found. Each group's
real location count is verified later from the brand's own website.

Size classes (agreed project definition):
    single 1 | small_group 2-5 | regional_group 6-15 | excluded_chain 16+

Output contains Google-derived names, so it is written to data/raw/working/ (git-ignored, temporary).

Usage: python -m src.discovery.brands
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections import defaultdict
from datetime import date

from ..common.config import DATA_RAW, DB_PATH, load_yaml
from ..common.normalize import norm_name

# Neighbourhood / municipality words that commonly follow a brand name.
PLACE_WORDS = {
    "vancouver", "burnaby", "surrey", "richmond", "coquitlam", "port", "moody", "delta", "langley", "ladner",
    "tsawwassen", "north", "west", "new", "westminster", "maple", "ridge", "pitt", "meadows", "white", "rock",
    "metrotown", "brentwood", "kingsway", "lougheed", "guildford", "newton", "cloverdale", "fleetwood",
    "willowbrook", "walnut", "grove", "kitsilano", "kits", "downtown", "dt", "yaletown", "gastown", "commercial",
    "main", "cambie", "broadway", "robson", "davie", "denman", "granville", "oakridge", "marpole", "kerrisdale",
    "dunbar", "point", "grey", "ubc", "lonsdale", "edgemont", "ambleside", "park", "royal", "dundarave",
    "steveston", "aberdeen", "brighouse", "ironwood", "sapperton", "queensborough", "uptown", "edmonds",
    "highgate", "hastings", "heights", "south", "east", "city", "centre", "center", "central", "station",
    "square", "mall", "village", "crossing", "location", "street", "st", "ave", "rd",
}
SPLIT = re.compile(r"\s+(?:-|–|—|\||@|/|at)\s+|\s*\(", re.I)


def brand_key(name: str) -> str:
    head = SPLIT.split(name or "", maxsplit=1)[0]
    words = re.sub(r"[^a-z0-9& ']+", " ", head.lower()).split()
    while len(words) > 1 and words[-1] in PLACE_WORDS:   # strip trailing location words
        words.pop()
    return norm_name(" ".join(words))


def size_class(n: int) -> str:
    if n <= 1:
        return "single"
    if n <= 5:
        return "small_group"
    if n <= 15:
        return "regional_group"
    return "excluded_chain"


def main() -> None:
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    rows = conn.execute(
        "SELECT g.place_id, g.discovered_in, g.screen_status, g.screen_reason, c.payload_json "
        "FROM google_places g JOIN google_cache c ON c.place_id = g.place_id AND c.tier = 'screen_pro'").fetchall()
    groups: dict[str, list[dict]] = defaultdict(list)
    for pid, area, status, reason, payload in rows:
        p = json.loads(payload)
        name = (p.get("displayName") or {}).get("text", "")
        k = brand_key(name)
        if k:
            groups[k].append({"place_id": pid, "name": name, "area": area, "status": status, "reason": reason or ""})

    out = DATA_RAW / "working" / f"brand_clusters_{date.today().isoformat()}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    multi = sorted(((k, v) for k, v in groups.items() if len(v) > 1), key=lambda kv: -len(kv[1]))
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["brand_key", "locations_found", "size_class_lower_bound", "chain_listed", "areas", "example_names"])
        for k, v in multi:
            chain = any(x["reason"].startswith("chain") for x in v)
            w.writerow([k, len(v), size_class(len(v)), chain, ";".join(sorted({x["area"] for x in v})),
                        " | ".join(sorted({x["name"] for x in v})[:4])])
    classes: dict[str, int] = defaultdict(int)
    for k, v in groups.items():
        if not any(x["reason"].startswith("chain") for x in v):
            classes[size_class(len(v))] += 1
    print(f"{len(rows)} screened places -> {len(groups)} brands; non-chain brands by size: {dict(classes)}")
    print(f"multi-location brands written to {out}")


if __name__ == "__main__":
    main()
