"""Select the random baseline sample: ~100 restaurants drawn at random from City of Vancouver business licences.

Purpose: a population benchmark. The research sample was chosen on purpose (groups, takeout-heavy searches,
new openings); the baseline shows what a typical Vancouver restaurant looks like, so research-sample findings
(platform shares, score levels) can be compared against it.

Sampling frame (fixed before drawing):
  * City of Vancouver open data business licences, businesstype Restaurant or Limited Service Food
    Establishment (as already loaded into licence_records)
  * current licence folder year only (licence number prefix = latest year present), status Issued
  * one record per business name + address (renewal duplicates removed)
Scope rules applied while walking the seeded random order (each excluded record is counted with its reason):
  * not a restaurant premises: food trucks, caterers, commissaries, convenience/grocery (same rule as the
    new-opening lane) plus institutional food service (school, hospital, care home, cafeteria, golf club, church), matched on the trade name
National chains are NOT excluded: they are part of the population. They are flagged and fail the scoring gate.

Inclusion never depends on whether a website or Google listing exists: no website is itself a finding.

Usage: python -m src.collection.baseline [--n 100]
"""
from __future__ import annotations

import argparse
import json
import random
import re

from ..common.config import DATA_PROCESSED, load_yaml
from ..common.db import connect, now_iso
from ..common.normalize import norm_name
from ..discovery.screen import chain_match
from ..licences.new_openings import NON_RESTAURANT, display_name

SEED = 20261126
INSTITUTIONAL = re.compile(r"\b(school|academy|college|university|ubc|hospital|care home|care centre|seniors?|"
                           r"cafeteria|daycare|church|legion|golf club|community cent(?:re|er)|food services?|"
                           r"food bank|shelter)\b", re.I)


def frame(conn) -> list:
    year = conn.execute("SELECT MAX(substr(licence_id,1,2)) FROM licence_records WHERE city='vancouver'").fetchone()[0]
    rows = conn.execute("SELECT * FROM licence_records WHERE city='vancouver' AND status='Issued' AND "
                        "substr(licence_id,1,2)=? ORDER BY licence_id", (year,)).fetchall()
    seen, out = set(), []
    for r in rows:
        key = (norm_name(r["trade_name"] or r["name"]), (r["address"] or "").upper())
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    args = ap.parse_args()
    conn = connect()
    if conn.execute("SELECT COUNT(*) FROM sample_members WHERE lane='baseline'").fetchone()[0]:
        raise SystemExit("baseline already selected; delete lane='baseline' rows first to reselect")
    chains = load_yaml("chains")["chains"]
    fr = frame(conn)
    order = list(fr)
    random.Random(SEED).shuffle(order)
    excluded: dict[str, int] = {}
    picked, n_chain, now = 0, 0, now_iso()
    for r in order:
        if picked >= args.n:
            break
        name = display_name(r["trade_name"] or r["name"] or "")
        text = f"{name} {r['category'] or ''}"   # trade name only: legal names like "X Food Services Ltd" mislead
        reason = ("not_restaurant_premises" if NON_RESTAURANT.search(text) else
                  "institutional_food_service" if INSTITUTIONAL.search(text) else None)
        if reason:
            excluded[reason] = excluded.get(reason, 0) + 1
            continue
        chain = bool(chain_match(name, chains))
        n_chain += chain
        conn.execute("INSERT INTO sample_members (lane, member_type, licence_record_id, brand_key, segment, area, "
                     "selection_reason, selected_at) VALUES ('baseline','single',?,?,'vancouver','vancouver',?,?)",
                     (r["record_id"], norm_name(name),
                      f"baseline: seeded random draw ({SEED}) from Vancouver licence frame" +
                      ("; national chain (flagged, gate-fail)" if chain else ""), now))
        picked += 1
    conn.commit()
    walked = picked + sum(excluded.values())
    report = {"seed": SEED, "frame_size": len(fr), "records_walked": walked, "selected": picked,
              "national_chains_in_selection": n_chain, "excluded_while_walking": excluded,
              "selected_at": now}
    (DATA_PROCESSED / "baseline_frame.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
