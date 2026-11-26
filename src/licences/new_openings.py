"""Identify likely new restaurant openings from licence records (the 'new_opening' lane).

Only cities that publish dates can be used in v1. Undated cities (Burnaby, Surrey, Township of Langley,
Delta) can only show 'new' rows by comparing weekly snapshots over time; the baseline was taken 2026-11-25.

Per-city rules (from the earlier scanner's procedure plus checks on the 2026-11-25 data):
  vancouver        licence folder year = current year (licence number prefix), status Issued or Pending,
                   and the trade name / name never appears under an earlier folder year (removes renewals).
  coquitlam        application date (INDATE) on/after the cutoff and NOT the 1st of a month
                   (renewals are batch-created on the 1st).
  new_westminster  application or approval date on/after the cutoff.
  port_moody       original application date on/after the cutoff.
  maple_ridge      issue date on/after the cutoff.
All cities: closed/cancelled statuses removed; national chains removed (config/chains.yaml).

This is a candidate list. A licence is evidence of an application or approval, not proof the restaurant
has opened; opening status is verified later (website, news, Google business status).
"""
from __future__ import annotations

import argparse
import csv
import re
import sqlite3
from datetime import date

from ..common.config import DATA_PROCESSED, DB_PATH, load_yaml
from ..common.normalize import norm_name
from ..discovery.screen import chain_match

CLOSED = {"gone out of business", "cancelled", "inactive", "closed", "expired", "refused", "withdrawn"}
# Formats outside v1 scope (no fixed restaurant premises or not a restaurant), matched on name + category.
NON_RESTAURANT = re.compile(r"\b(truck|mobile food|food vendor|convenience|grocery|food production|community kitchen|"
                            r"common kitchen|commissary|bike park|caterers?|catering)\b", re.I)


def display_name(raw: str) -> str:
    """'1458057 BC LTD CHICKO CHICKEN' -> 'CHICKO CHICKEN'; 'X LTD DBA Y' -> 'Y'; 'X LTD (Y)' -> 'Y'."""
    s = (raw or "").strip()
    m = re.search(r"(?:\bDBA\b|\bO/A\b)\s+(.+)$", s, re.I) or re.search(r"\(([^)]+)\)\s*$", s)
    if m:
        return m.group(1).strip()
    s = re.sub(r"^\d{6,8}\s+B\.?C\.?\s+LTD\.?\s*", "", s, flags=re.I)
    return s.strip()


def _name(r) -> str:
    return display_name(r["trade_name"] or r["name"] or "")


def candidates(conn, cutoff: str, chains: list[str]) -> list[dict]:
    conn.row_factory = sqlite3.Row
    out: list[dict] = []
    cur_year = cutoff[2:4] if cutoff[:4] == str(date.today().year) else str(date.today().year)[2:]

    # Vancouver: new names in the current folder year
    van = conn.execute("SELECT * FROM licence_records WHERE city='vancouver'").fetchall()
    earlier = {norm_name(n) for r in van if (r["licence_id"] or "")[:2] < cur_year
               for n in (r["trade_name"], r["name"]) if n}
    for r in van:
        if (r["licence_id"] or "")[:2] != cur_year or (r["status"] or "").lower() not in ("issued", "pending"):
            continue
        if norm_name(r["trade_name"]) in earlier or norm_name(r["name"]) in earlier:
            continue
        if r["status"] == "Issued" and (r["issued_date"] or "") < cutoff:
            continue
        out.append(dict(r, rule="vancouver: new name in current folder year"))

    rules = {
        "coquitlam": lambda r: (r["application_date"] or "") >= cutoff and not (r["application_date"] or "").endswith("-01"),
        "new_westminster": lambda r: max(r["application_date"] or "", r["issued_date"] or "") >= cutoff,
        "port_moody": lambda r: (r["application_date"] or "") >= cutoff,
        "maple_ridge": lambda r: (r["issued_date"] or "") >= cutoff,
    }
    for city, ok in rules.items():
        for r in conn.execute("SELECT * FROM licence_records WHERE city=?", (city,)):
            if ok(r):
                out.append(dict(r, rule=f"{city}: dated on/after cutoff"))

    kept, seen = [], set()
    for r in out:
        if (r["status"] or "").lower() in CLOSED:
            continue
        if chain_match(_name(r), chains):
            continue
        if NON_RESTAURANT.search(f"{_name(r)} {r['category'] or ''}"):
            continue
        r["display_name"] = _name(r)
        key = (r["city"], norm_name(_name(r)))
        if key in seen:
            continue
        seen.add(key)
        kept.append(r)
    return kept


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2026-06-01", help="cutoff date (ISO)")
    args = ap.parse_args()
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    rows = candidates(conn, args.since, load_yaml("chains")["chains"])
    path = DATA_PROCESSED / "new_opening_candidates.csv"
    cols = ["record_id", "city", "display_name", "trade_name", "name", "address", "status", "issued_date", "application_date", "category",
            "employees", "local_area", "licence_id", "rule", "source_url"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    by_city: dict[str, int] = {}
    for r in rows:
        by_city[r["city"]] = by_city.get(r["city"], 0) + 1
    print(f"{len(rows)} new-opening candidates since {args.since}: {by_city}\n-> {path}")


if __name__ == "__main__":
    main()
