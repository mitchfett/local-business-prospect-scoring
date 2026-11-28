"""Score a live analysis with the committed Project 1 model (config/scoring.yaml), unchanged.

Location count, cuisine and ownership come from the Claude brief when there is one, and count only when their
supporting quote was found on the page. Without them those inputs score neutral and confidence drops, exactly as
in the batch model.
"""
from __future__ import annotations

from ..scoring import score as model
from .analyze import Report


def to_model_signals(rep: Report, brief: dict | None = None) -> tuple[dict, dict]:
    S = rep.signals
    sig: dict[str, list] = {}

    def put(key, value, status="verified"):
        sig[key] = [(value, status)]

    def obs(key):   # unknown -> not observable; found/not_found -> observed
        return S.get(key) and S[key].status != "unknown"

    put("ordering_setup", S["ordering_setup"].value if obs("ordering_setup") else "not_observable")
    put("ordering_platform", S["ordering_platform"].value)
    put("delivery_marketplace_links", S["delivery_marketplace_links"].value)
    put("loyalty_program", S["loyalty_program"].value if obs("loyalty_program") else "not_observable")
    put("email_capture", S["email_signup"].value if obs("email_signup") else "not_observable")
    if S.get("pagespeed_mobile") and S["pagespeed_mobile"].status == "found":
        put("pagespeed_mobile", S["pagespeed_mobile"].value)
    if S["owner_customer"].value == "yes":
        put("owner_customer", "yes")

    if S.get("location_count") and S["location_count"].status == "found":
        put("location_count", S["location_count"].value)          # quoted from the page by rule
    b = {"lane": "live", "cuisine": None, "group_id": None}
    if S["franchising"].value == "present":
        put("ownership_model", "franchise")
    br, chk = (brief or {}).get("brief"), (brief or {}).get("checks", {})
    if br:
        if br.get("location_count") and chk.get("location_quote_verified") and "location_count" not in sig:
            put("location_count", br["location_count"])
        if br.get("ownership") == "franchise_system":
            put("ownership_model", "franchise")
        elif br.get("ownership") == "corporate_group":
            put("ownership_model", "corporate_owned (presumed)")
        if br.get("cuisine") and br["cuisine"] not in ("other", "cafe_or_bakery", "bubble_tea_or_dessert"):
            b["cuisine"] = br["cuisine"]
    n = int(sig.get("location_count", [(1, "")])[0][0] or 1)
    if n > 1:
        b["group_id"] = 1
    return sig, b


def live_score(rep: Report, brief: dict | None = None) -> dict:
    sig, b = to_model_signals(rep, brief)
    gate, why = model.gate(sig)
    r = model.score_business(b, sig, model.CFG["weights"])
    return {"total": round(r["total"], 1), "tier": r["tier"], "confidence": r["confidence"],
            "categories": {k: round(100 * v, 1) for k, v in r["cat"].items()},
            "reasons": r["reasons"], "unknowns": r["unknowns"], "gate": gate, "gate_reason": why}
