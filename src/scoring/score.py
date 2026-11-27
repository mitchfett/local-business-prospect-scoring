"""Score every business with the model in config/scoring.yaml and write scores + plain-English explanations.

Also runs a weight-sensitivity test: each category weight is moved +/-10 points (others rescaled) and the
stability of the High tier / top 15 is reported.

Usage: python -m src.scoring.score [--version v1.1]
  --version labels a re-run with the SAME config/scoring.yaml rules on corrected input data (e.g. after
  verification). A change to weights, rules or tiers needs a new committed config, not just a new label.
"""
from __future__ import annotations

import argparse
import itertools
import json
from collections import defaultdict

from ..common.config import DATA_PROCESSED, load_yaml
from ..common.db import connect, now_iso

CFG = load_yaml("scoring")
N = CFG["neutral"]


def signals_by_business(conn) -> dict[int, dict[str, list]]:
    out: dict[int, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for r in conn.execute("SELECT business_id, signal_key, value, evidence_status FROM signals"):
        out[r["business_id"]][r["signal_key"]].append((r["value"], r["evidence_status"]))
    return out


def first(sig: dict, key: str, default=None):
    return sig[key][0][0] if sig.get(key) else default


# ---- category sub-scores: each returns (score 0-1, observed: bool, reason) ----------------------------------

def ordering_gap(sig) -> tuple[float, bool, str]:
    c = CFG["digital_gap"]["ordering_gap"]
    setup = first(sig, "ordering_setup", "not_observable")
    platform = first(sig, "ordering_platform", "") or ""
    mk = first(sig, "delivery_marketplace_links", "not_found")
    has_mk = mk not in (None, "not_found")
    if setup == "direct_online_ordering":
        pos = any(p in CFG["digital_gap"]["pos_native_platforms"] for p in platform.split(";"))
        key = ("pos_native" if pos else "standalone") + ("_with_marketplaces" if has_mk else "")
        why = f"direct ordering via {platform or 'unidentified platform'}" + (f" plus delivery apps ({mk})" if has_mk else "")
    else:
        key = setup if setup in c else "unclear"
        why = {"marketplace_only": "only delivery-app ordering found", "none_found": "no online ordering found",
               "not_observable": "ordering setup not observable"}.get(setup, setup.replace("_", " "))
    return c[key], setup not in ("not_observable", "unclear"), why


def retention_gap(sig) -> tuple[float, bool, str]:
    c = CFG["digital_gap"]["retention_gap"]
    loy, email = first(sig, "loyalty_program", "not_observable"), first(sig, "email_capture", "not_observable")
    if "not_observable" in (loy, email):
        return N, False, "retention tools not observable"
    present = sum(v == "present" for v in (loy, email))
    base = c["both_present"] if present == 2 else c["one_present"] if present == 1 else c["neither_found"]
    if email == "broken":
        base = min(1.0, base + c["broken_email_bonus"])
    why = {2: "loyalty and email capture both present", 1: "only one of loyalty / email capture found",
           0: "no loyalty program or email capture found"}[present]
    if email == "broken":
        why += "; email signup form visibly broken"
    if loy == "not_live":
        why += "; loyalty program stated as under construction"
    return base, True, why


def mobile_performance(sig) -> tuple[float, bool, str]:
    c = CFG["digital_gap"]["mobile_performance"]
    v = first(sig, "pagespeed_mobile")
    if v in (None, "None"):
        return N, False, "no PageSpeed result"
    v = int(float(v))
    s = c["below_50"] if v < 50 else c["50_to_89"] if v < 90 else c["90_plus"]
    return s, True, f"mobile PageSpeed {v}"


def locations(sig, b) -> tuple[float, bool, str]:
    c = CFG["account_value"]["locations"]
    n = int(float(first(sig, "location_count", 1) or 1))
    status = sig["location_count"][0][1] if sig.get("location_count") else "unconfirmed"
    cls = "single" if n <= 1 else "small_group" if n <= 5 else "regional_group"
    return c[cls], status == "verified", f"{n} location{'s' if n != 1 else ''}" + ("" if status == "verified" else " (lower bound)")


def growth(sig, b) -> tuple[float, bool, str]:
    c = CFG["account_value"]["growth"]
    flags = {v for v, _ in sig.get("flag", [])}
    if b["lane"] == "new_opening":
        return c["new_opening"], True, "recently licensed (new opening)"
    if flags & {"alberta_location_link_calgary", "us_locations"} or first(sig, "ownership_model") == "franchise":
        return c["expansion_evidence"], True, "expansion evidence (new markets or franchising)"
    return c["not_observed"], False, "no growth evidence observed"


def takeout(sig, b) -> tuple[float, bool, str]:
    c = CFG["model_fit"]["takeout_orientation"]
    flags = {v for v, _ in sig.get("flag", [])}
    if flags & {"pub_format", "brewery_not_restaurant_focus"}:
        return c["dine_in_or_bar"], True, "bar / pub format"
    if b["cuisine"] and f"{b['cuisine']} restaurant" in CFG["model_fit"]["takeout_heavy_queries"]:
        return c["takeout_heavy"], True, f"takeout-heavy category ({b['cuisine']})"
    if first(sig, "ordering_setup") in ("direct_online_ordering", "marketplace_only",
                                         "storefront_delivery_plus_phone_pickup", "marketplace_and_app"):
        return c["takeout_heavy"], True, "takes orders for pickup/delivery"
    return c["mixed_or_unknown"], False, "takeout orientation unclear"


def decision(sig, b) -> tuple[float, bool, str]:
    c = CFG["model_fit"]["decision_structure"]
    own = (first(sig, "ownership_model") or "").lower()
    if "franchise" in own:
        return c["franchise_system"], True, "franchise system (head-office account)"
    if "corporate" in own:
        return c["corporate_group"], "presumed" not in own, "corporate-owned group" + (" (presumed)" if "presumed" in own else "")
    if b["group_id"] is None:
        return c["independent"], True, "independent single location"
    return c["unknown"], False, "group ownership model unknown"


def gate(sig) -> tuple[str, str]:
    flags = {v for v, _ in sig.get("flag", [])}
    # national_chain / not_restaurant_premises: the chains.yaml and non-restaurant exclusions that the research
    # lanes applied at selection time, applied here to the baseline lane (which keeps them to stay a true sample).
    bad = flags & (set(CFG["gate_fail_flags"]) | {"national_chain", "not_restaurant_premises"})
    if first(sig, "owner_customer") == "yes":
        bad.add("owner_customer")
    n = first(sig, "location_count")
    if n and int(float(n)) > 15:
        bad.add("exceeds_15_locations")
    return ("fail", ",".join(sorted(bad))) if bad else ("pass", "")


def score_business(b, sig, weights) -> dict:
    parts = {
        "digital_gap": [(CFG["digital_gap"]["parts"]["ordering_gap"], *ordering_gap(sig)),
                        (CFG["digital_gap"]["parts"]["retention_gap"], *retention_gap(sig)),
                        (CFG["digital_gap"]["parts"]["mobile_performance"], *mobile_performance(sig))],
        "account_value": [(CFG["account_value"]["parts"]["locations"], *locations(sig, b)),
                          (CFG["account_value"]["parts"]["growth"], *growth(sig, b))],
        "model_fit": [(CFG["model_fit"]["parts"]["takeout_orientation"], *takeout(sig, b)),
                      (CFG["model_fit"]["parts"]["decision_structure"], *decision(sig, b))],
        "cx_signals": [(1.0, CFG["cx_signals"]["default"], False, "customer-experience review deferred")],
    }
    cat = {k: sum(w * s for w, s, _, _ in v) for k, v in parts.items()}
    total = 100 * sum(weights[k] * cat[k] for k in cat)
    key_inputs = [parts["digital_gap"][0], parts["digital_gap"][1], parts["digital_gap"][2], parts["account_value"][0]]
    obs = sum(1 for _, _, o, _ in key_inputs if o) / len(key_inputs)
    conf = "high" if obs >= CFG["confidence"]["high"] else "medium" if obs >= CFG["confidence"]["medium"] else "low"
    tier = ("high" if total >= CFG["tiers"]["high"] and conf != "low" else
            "medium" if total >= CFG["tiers"]["medium"] else "low")
    reasons = [r for v in parts.values() for _, _, _, r in v]
    unknowns = [r for v in parts.values() for _, _, o, r in v if not o]
    return {"cat": cat, "total": total, "confidence": conf, "tier": tier, "reasons": reasons, "unknowns": unknowns}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default=CFG["model_version"])
    version = ap.parse_args().version
    conn = connect()
    sigs = signals_by_business(conn)
    biz = conn.execute("SELECT * FROM businesses").fetchall()
    weights = CFG["weights"]
    conn.execute("DELETE FROM scores WHERE model_version=?", (version,))
    results = {}
    for b in biz:
        sig = sigs[b["business_id"]]
        g, why = gate(sig)
        conn.execute("UPDATE businesses SET gate_status=?, gate_reason=? WHERE business_id=?", (g, why, b["business_id"]))
        if g == "fail":
            continue
        r = score_business(b, sig, weights)
        results[b["business_id"]] = r
        expl = {"drivers": r["reasons"], "unknowns": r["unknowns"]}
        conn.execute("INSERT INTO scores (business_id, model_version, digital_gap, account_value, model_fit, cx_signals, "
                     "total, confidence, tier, explanation, computed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (b["business_id"], version, *(round(100 * r["cat"][k], 1) for k in
                      ("digital_gap", "account_value", "model_fit", "cx_signals")), round(r["total"], 1),
                      r["confidence"], r["tier"], json.dumps(expl), now_iso()))
    conn.commit()

    # ---- sensitivity: move each weight +/-10 points, rescale the rest (research lanes only) ----
    lanes = {b["business_id"]: b["lane"] for b in biz}
    results = {bid: r for bid, r in results.items() if lanes[bid] != "baseline"}
    base_top = {k for k, _ in sorted(results.items(), key=lambda kv: -kv[1]["total"])[:15]}
    sens = []
    for k, d in itertools.product(weights, (-0.10, 0.10)):
        w = dict(weights)
        w[k] = max(0.0, w[k] + d)
        rest = sum(v for kk, v in w.items() if kk != k)
        scale = (1 - w[k]) / rest
        w = {kk: (v if kk == k else v * scale) for kk, v in w.items()}
        tot = {bid: 100 * sum(w[c] * r["cat"][c] for c in w) for bid, r in results.items()}
        top = {bid for bid, _ in sorted(tot.items(), key=lambda kv: -kv[1])[:15]}
        sens.append({"weight": k, "change": d, "top15_overlap": len(top & base_top)})
    always = set(base_top)
    for k, d in itertools.product(weights, (-0.10, 0.10)):
        w = dict(weights); w[k] = max(0.0, w[k] + d)
        rest = sum(v for kk, v in w.items() if kk != k); scale = (1 - w[k]) / rest
        w = {kk: (v if kk == k else v * scale) for kk, v in w.items()}
        tot = {bid: 100 * sum(w[c] * r["cat"][c] for c in w) for bid, r in results.items()}
        always &= {bid for bid, _ in sorted(tot.items(), key=lambda kv: -kv[1])[:15]}
    (DATA_PROCESSED / f"sensitivity_{version}.json").write_text(json.dumps(
        {"scenarios": sens, "always_top15_business_ids": sorted(always)}, indent=1), encoding="utf-8")

    tiers = defaultdict(int)
    for r in results.values():
        tiers[r["tier"]] += 1
    n_base = conn.execute("SELECT COUNT(*) FROM scores s JOIN businesses b USING (business_id) WHERE "
                          "b.lane='baseline' AND s.model_version=?", (version,)).fetchone()[0]
    print(f"baseline scored (excluded from tiers/sensitivity below): {n_base}")
    gated = conn.execute("SELECT COUNT(*) FROM businesses WHERE gate_status='fail' AND lane!='baseline'").fetchone()[0]
    print(f"scored {len(results)}, gate-failed {gated}; tiers {dict(tiers)}")
    print("sensitivity (top-15 overlap of 15):", [(s['weight'], s['change'], s['top15_overlap']) for s in sens])
    print(f"in top 15 under every scenario: {len(always)}")


if __name__ == "__main__":
    main()
