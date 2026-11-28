"""Evaluate the live account-research tool against Project 1's reviewed labels.

Two parts:

  --signals   (free) Re-run the live analyzer on every in-scope Project 1 site and compare its rule-based signals
              with the labels Project 1 settled on after AI review and live verification. Also scores it on the
              hand-checked subset (data/manual/verification_results.csv) on its own.
  --briefs N  (calls Claude, costs money) Generate briefs for N sites and check grounding: share of key points
              whose quote is found word for word on the pages, location counts against Project 1's verified
              counts, and emails that state an absence as fact.

Caveat printed with every result: sites change. Labels are from 2026-11-25/27; the live run is today.
Per-site rows go to data/raw/eval/ (git-ignored, may contain licence names); aggregates to data/processed/.

Usage: python -m src.live.evaluate --signals
       python -m src.live.evaluate --briefs 5 [--sample-seed 7]
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from ..common.config import DATA_PROCESSED, DATA_RAW, ROOT
from ..common.db import connect, now_iso
from .analyze import analyze

OUT_RAW = DATA_RAW / "eval"
FIELDS = ("ordering_setup", "ordering_platform", "delivery_marketplace_links", "loyalty_program", "email_capture")


def reference_sites(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT m.member_id, b.business_id, b.name, b.website, b.lane FROM sample_members m "
        "JOIN businesses b ON b.business_id = m.business_id "
        "WHERE b.gate_status = 'pass' AND b.website IS NOT NULL AND b.website != ''").fetchall()
    sites = []
    for r in rows:
        sig = {k: v for k, v in conn.execute(
            "SELECT signal_key, value FROM signals WHERE business_id = ? AND signal_key IN (%s)" % ",".join("?" * len(FIELDS)),
            (r["business_id"], *FIELDS)).fetchall()}
        loc = conn.execute("SELECT value, evidence_status FROM signals WHERE business_id = ? AND signal_key = "
                           "'location_count'", (r["business_id"],)).fetchone()
        if loc and loc["evidence_status"] == "verified":
            sig["verified_locations"] = int(float(loc["value"]))
        sites.append({**dict(r), "ref": sig, "ref_locations": dict(loc) if loc else None})
    return sites


# --- comparable forms: both sides reduced to the same coarse categories -----------------------------------------

def ord_cat(v: str | None) -> str | None:
    if v in (None, "not_observable", "unclear"):
        return None                              # no reference label: excluded
    return {"direct_online_ordering": "direct", "marketplace_only": "marketplace",
            "marketplace_and_app": "marketplace", "storefront_delivery_plus_phone_pickup": "direct",
            "none_found": "none"}.get(v, v)


def present(v: str | None) -> bool | None:
    if v in (None, "not_observable", "unclear"):
        return None
    return v in ("present", "not_live", "broken")    # a tool that exists, even unfinished, counts as present


def any_market(v: str | None) -> bool | None:
    return None if v is None else v != "not_found"


def live_values(rep) -> dict:
    S = rep.signals
    if rep.status != "ok":
        return {}
    unk = lambda k: S[k].status == "unknown"
    return {
        "ordering": None if unk("ordering_setup") else ord_cat(S["ordering_setup"].value),
        "platform": S["ordering_platform"].value or None,
        "marketplace": any_market(S["delivery_marketplace_links"].value),
        "loyalty": None if unk("loyalty_program") else present(S["loyalty_program"].value),
        "email": None if unk("email_signup") else present(S["email_signup"].value),
        "locations": int(S["location_count"].value) if S["location_count"].status == "found" else None,
    }


def ref_values(ref: dict) -> dict:
    plat = ref.get("ordering_platform")
    return {"ordering": ord_cat(ref.get("ordering_setup")),
            "platform": plat if plat and not plat.startswith("unidentified") else None,
            "marketplace": any_market(ref.get("delivery_marketplace_links")),
            "loyalty": present(ref.get("loyalty_program")), "email": present(ref.get("email_capture")),
            "locations": ref.get("verified_locations")}


def platforms(v: str) -> set[str]:
    alias = {"toast_or_own_page": "toast"}
    return {alias.get(p, p) for p in v.split(";") if p and not p.startswith(("unidentified", "app_unidentified"))}


def agreement(rows: list[dict]) -> dict:
    out = {}
    for f in ("ordering", "platform", "marketplace", "loyalty", "email", "locations"):
        pairs = [(r["live"].get(f), r["ref"].get(f)) for r in rows if r["status"] == "ok"]
        if f == "locations":  # only where Project 1 verified a count; a miss (None) counts against
            pairs = [(a, b) for a, b in pairs if b and b > 1]
            same = lambda a, b: a == b
        elif f == "platform":   # only where the reference identified a platform; any shared platform counts
            pairs = [(a, b) for a, b in pairs if b]
            same = lambda a, b: bool(a) and bool(platforms(a) & platforms(b))
        else:
            pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
            same = lambda a, b: a == b
        hit = sum(same(a, b) for a, b in pairs)
        conf = Counter(f"live={a}|ref={b}" for a, b in pairs if not same(a, b))
        out[f] = {"compared": len(pairs), "agree": hit, "rate": round(hit / len(pairs), 3) if pairs else None,
                  "disagreements": dict(conf.most_common(6))}
    return out


def hand_checked(rows: list[dict]) -> dict:
    """Score the live tool on the facts re-checked in a live browser (verification_results.csv)."""
    by_member = {r["member_id"]: r for r in rows}
    key_map = {"loyalty_program": "loyalty", "email_capture": "email", "delivery_marketplace_links": "marketplace"}
    res = Counter()
    detail = []
    with open(ROOT / "data/manual/verification_results.csv", encoding="utf-8") as f:
        for v in csv.DictReader(f):
            if v["signal"] not in key_map or v["verdict"] == "could_not_check":
                continue
            r = by_member.get(int(v["member_id"]))
            if not r or r["status"] != "ok":
                res["site_unavailable"] += 1
                continue
            truth_raw = v["corrected_value"] if v["verdict"] in ("disagree", "corrected") else v["recorded_value"]
            truth = any_market(truth_raw) if v["signal"] == "delivery_marketplace_links" else present(truth_raw)
            got = r["live"].get(key_map[v["signal"]])
            res["unknown" if got is None else "correct" if got == truth else "wrong"] += 1
            detail.append({"member_id": v["member_id"], "signal": v["signal"], "truth": truth, "live": got})
    return {"counts": dict(res), "rows": detail}


def summarise(rows: list[dict]) -> dict:
    secs = sorted(r["seconds"] for r in rows if r["seconds"])
    return {
        "sites": len(rows),
        "status": dict(Counter(r["status"] for r in rows)),
        "median_seconds": secs[len(secs) // 2] if secs else None,
        "agreement_with_project1_labels": agreement(rows),
        "hand_checked_subset": hand_checked(rows)["counts"],
        "caveat": "Reference labels were collected 2026-11-25/27; sites may have changed since. The live tool "
                  "shares its rules with Project 1, so agreement mainly shows the rules reproduce; the hand-checked "
                  "subset (facts re-checked in a live browser) is the accuracy test.",
    }


def run_signals(workers: int = 4) -> dict:
    conn = connect()
    sites = reference_sites(conn)
    print(f"Re-running the live analyzer on {len(sites)} sites ({workers} at a time)...", flush=True)

    def one(s):
        try:
            rep, _ = analyze(s["website"])
            return s, rep.status, live_values(rep), rep.seconds
        except Exception as e:      # one bad site must not stop the eval
            return s, f"error:{type(e).__name__}", {}, None

    rows = []
    with ThreadPoolExecutor(workers) as ex:
        for s, status, live, secs in ex.map(one, sites):
            rows.append({"member_id": s["member_id"], "lane": s["lane"], "status": status, "seconds": secs,
                         "live": live, "ref": ref_values(s["ref"])})
            print(f"  {s['member_id']:>3} {status:<14} {live}", flush=True)
    summary = {"run_at": now_iso(), **summarise(rows)}
    OUT_RAW.mkdir(parents=True, exist_ok=True)
    (OUT_RAW / "signals_rows.json").write_text(json.dumps({"rows": rows, "hand": hand_checked(rows)}, indent=1),
                                                encoding="utf-8")
    (DATA_PROCESSED / "eval_live_signals.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


ABSENCE_AS_FACT = re.compile(r"\b(you|they) (don't|do not|doesn't|does not) (have|offer)\b|\bno (loyalty|rewards|email|"
                             r"newsletter|online ordering)\b(?! (program )?(on|that) (the|your) (site|website))", re.I)


def run_briefs(n: int, seed: int) -> dict:
    from .brief import make_brief      # imported here so --signals works without the anthropic key
    conn = connect()
    sites = [s for s in reference_sites(conn) if s["lane"] != "baseline"]   # named businesses only
    random.Random(seed).shuffle(sites)
    rows, cost_in, cost_out = [], 0, 0
    for s in sites:
        if len(rows) >= n:
            break
        rep, pages = analyze(s["website"])
        if rep.status != "ok":
            continue
        out = make_brief(rep, pages)
        if "error" in out:
            rows.append({"member_id": s["member_id"], "error": out["error"]})
            continue
        b, chk = out["brief"], out["checks"]
        ref_loc = s["ref_locations"]
        loc_ok = None
        if ref_loc and ref_loc["evidence_status"] == "verified" and b["location_count"]:
            loc_ok = int(float(ref_loc["value"])) == b["location_count"]
        rows.append({"member_id": s["member_id"], "points_verified": chk["points_verified"],
                     "points_total": chk["points_total"], "location_correct": loc_ok,
                     "absence_as_fact": bool(ABSENCE_AS_FACT.search(b["email_body"] + " " + b["summary"])),
                     "email_words": len(b["email_body"].split()), "usage": out["usage"],
                     "brief": b, "checks": chk})
        cost_in += out["usage"]["input_tokens"]
        cost_out += out["usage"]["output_tokens"]
        print(f"  {s['member_id']:>3} points {chk['points_verified']}/{chk['points_total']} loc_ok={loc_ok}", flush=True)
    ok = [r for r in rows if "error" not in r]
    pv, pt = sum(r["points_verified"] for r in ok), sum(r["points_total"] for r in ok)
    summary = {
        "run_at": now_iso(), "briefs": len(ok), "errors": len(rows) - len(ok),
        "key_points_with_verified_quote": f"{pv}/{pt}",
        "location_count_correct": dict(Counter(str(r["location_correct"]) for r in ok)),
        "absence_stated_as_fact": sum(r["absence_as_fact"] for r in ok),
        "median_email_words": sorted(r["email_words"] for r in ok)[len(ok) // 2] if ok else None,
        "tokens": {"input": cost_in, "output": cost_out},
        "approx_cost_usd": round(cost_in * 4 / 1e6 + cost_out * 20 / 1e6, 3),
    }
    OUT_RAW.mkdir(parents=True, exist_ok=True)
    (OUT_RAW / "brief_rows.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    (DATA_PROCESSED / "eval_live_briefs.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--signals", action="store_true")
    ap.add_argument("--briefs", type=int)
    ap.add_argument("--rescore", action="store_true", help="recompute the signal summary from saved rows")
    ap.add_argument("--sample-seed", type=int, default=7)
    args = ap.parse_args()
    if args.rescore:
        rows = json.loads((OUT_RAW / "signals_rows.json").read_text(encoding="utf-8"))["rows"]
        old = json.loads((DATA_PROCESSED / "eval_live_signals.json").read_text(encoding="utf-8"))
        summary = {"run_at": old["run_at"], **summarise(rows)}
        (DATA_PROCESSED / "eval_live_signals.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
        print(json.dumps(summary, indent=1))
    if args.signals:
        print(json.dumps(run_signals(), indent=1))
    if args.briefs:
        print(json.dumps(run_briefs(args.briefs, args.sample_seed), indent=1))


if __name__ == "__main__":
    main()
