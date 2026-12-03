"""Load the research sample into businesses, brand_groups, sources and signals.

Inputs: sample_members, data/raw/websites/*/summary.json (+ pagespeed.json), data/raw/extraction/ai_review_v1.json,
data/manual/group_ownership.csv, data/manual/sample_flags.csv, licence_records.

Names come from non-Google sources only: the restaurant's own website (og:site_name or <title>) or the licence.
Evidence status:
  verified                 - observed directly (detected link, verbatim excerpt, licence record, PageSpeed result)
  partially_verified       - an interpretation built on observed evidence, or an analyst note awaiting a source URL
  unconfirmed              - looked for and not found on the collected pages (absence is not proven)
  not_publicly_observable  - could not be assessed (no site, blocked, JavaScript-only)

Usage: python -m src.scoring.build   (rebuilds businesses/signals from scratch)
"""
from __future__ import annotations

import csv
import json
import re

from ..common.config import DATA_RAW, ROOT
from ..common.db import connect, now_iso
from ..licences.new_openings import display_name

AI_PATH = DATA_RAW / "extraction" / "ai_review_v1.json"
EXTRACTOR = "ai_review_v1"


def clean_title(s: dict) -> str | None:
    t = fix_mojibake(s.get("og_site_name") or s.get("title") or "")
    parts = [p.strip() for p in re.split(r"\s+[|–—-]\s+", t) if p.strip()]
    parts = [re.sub(r"^welcome to\s+", "", p, flags=re.I) for p in parts]
    parts = [p for p in parts if p.lower() not in GENERIC_TITLES]
    return parts[0] if parts else None


GENERIC_TITLES = {"home", "menu", "homepage", "welcome", "order online", "index"}


def fix_mojibake(s: str) -> str:
    """Pages without a declared charset were decoded as Latin-1; recover the intended UTF-8 text."""
    try:
        return s.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def brand_ownership(name: str | None, ownership: dict[str, dict]) -> dict | None:
    """The group_ownership.csv row whose full brand name appears in the business name, as whole words.

    Matching on the brand's first word alone made every '... Pizza' business inherit the 'Pizza 64' row.
    """
    n = (name or "").lower().replace("’", "'")
    for key, row in ownership.items():
        if re.search(r"(?<!\w)" + re.escape(key.replace("’", "'")) + r"(?!\w)", n):
            return row
    return None


def load_csv(path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


VERDICTS = ROOT / "data/manual/verification_results.csv"


def apply_verdicts(conn) -> None:
    """Apply recorded verification verdicts (data/manual/verification_results.csv) to the rebuilt signals.

    Rows are keyed by sample member_id, because business_ids are regenerated on every rebuild.
      agree            - value kept; evidence status kept (a confirmed absence is still an absence); check recorded
      disagree/corrected - value replaced with corrected_value and marked verified
      could_not_check  - nothing changed
    """
    if not VERDICTS.exists():
        return
    n = {"applied": 0, "corrected": 0, "missing": 0}
    for r in load_csv(VERDICTS):
        if r["verdict"] == "could_not_check":
            continue
        row = conn.execute("SELECT s.signal_id, s.value FROM signals s JOIN sample_members m USING (business_id) "
                           "WHERE m.member_id=? AND s.signal_key=?", (int(r["member_id"]), r["signal"])).fetchone()
        if not row:
            n["missing"] += 1
            print(f"  verdict not applied (signal missing): member {r['member_id']} {r['signal']}")
            continue
        by, at = r["method"], r["method"].rsplit(", ", 1)[-1]
        if r["verdict"] in ("disagree", "corrected") and r["corrected_value"] and r["corrected_value"] != row["value"]:
            conn.execute("UPDATE signals SET value=?, evidence_status='verified', verified_by=?, verified_at=?, "
                         "interpretation=? WHERE signal_id=?",
                         (r["corrected_value"], by, at, f"Corrected on verification (was {row['value']}): {r['note']}",
                          row["signal_id"]))
            n["corrected"] += 1
        else:
            conn.execute("UPDATE signals SET verified_by=?, verified_at=? WHERE signal_id=?", (by, at, row["signal_id"]))
        n["applied"] += 1
    print("verdicts:", n)


def main() -> None:
    conn = connect()
    for t in ("signals", "scores", "locations"):
        conn.execute(f"DELETE FROM {t}")
    conn.execute("UPDATE sample_members SET business_id=NULL")
    conn.execute("DELETE FROM businesses")
    conn.execute("DELETE FROM brand_groups")
    ai = {k: v for k, v in json.loads(AI_PATH.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    ownership = {r["brand"].lower(): r for r in load_csv(ROOT / "data/manual/group_ownership.csv")}
    overrides = {int(r["member_id"]): r for r in load_csv(ROOT / "data/manual/name_overrides.csv")}
    flags: dict[int, list[str]] = {}
    for r in load_csv(ROOT / "data/manual/sample_flags.csv"):
        flags.setdefault(int(r["member_id"]), []).append(r["flag"])
    now = now_iso()

    def source(url: str, stype: str, accessed: str, note: str | None = None) -> int:
        conn.execute("INSERT OR IGNORE INTO sources (url, source_type, accessed_at, usage_note) VALUES (?,?,?,?)",
                     (url, stype, accessed, note))
        return conn.execute("SELECT source_id FROM sources WHERE url=? AND accessed_at=?", (url, accessed)).fetchone()[0]

    def sig(bid, key, value, status, by, src=None, excerpt=None, interp=None):
        conn.execute("INSERT INTO signals (business_id, signal_key, value, evidence_status, excerpt, source_id, "
                     "extracted_by, extractor_version, interpretation, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (bid, key, None if value is None else str(value), status, excerpt, src, by,
                      EXTRACTOR if by == "ai" else "rules_v1", interp, now))

    members = conn.execute("SELECT * FROM sample_members ORDER BY member_id").fetchall()
    for m in members:
        mid = m["member_id"]
        sp = DATA_RAW / "websites" / str(mid) / "summary.json"
        s = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else None
        site_ok = bool(s and s.get("status") == "ok")
        rec = ai.get(str(mid), {})
        lic = conn.execute("SELECT * FROM licence_records WHERE record_id=?", (m["licence_record_id"],)).fetchone() \
            if m["licence_record_id"] else None

        # ---- identity (non-Google sources only) ----
        name, name_src = None, None
        if site_ok:
            name_src = source(s["final_url"], "restaurant_website", s["collected_at"])
            name = clean_title(s)
        if lic and m["lane"] in ("new_opening", "baseline"):
            name = None  # licence-based lanes: the licence trade name is the official record
        if mid in overrides:
            name = overrides[mid]["name"]
        if not name and lic:
            name = display_name(lic["trade_name"] or lic["name"] or "")
            name_src = source(lic["source_url"], "licence_open_data", lic["first_seen"],
                              "Open government data")
        if not name:
            name = f"[unresolved business, sample member {mid}]"
        cuisine = None
        if m["lane"] == "established":
            q = conn.execute("SELECT discovered_query FROM google_places WHERE place_id=?", (m["place_id"],)).fetchone()
            cuisine = q[0].replace(" restaurant", "") if q and q[0] != "restaurant" else None
        elif lic and m["lane"] == "new_opening":
            cuisine = (lic["category"] or "").lower() or None   # baseline: Vancouver category is a liquor class

        cur = conn.execute(
            "INSERT INTO businesses (name, name_source_id, lane, segment, municipality, cuisine, website, gate_status, "
            "last_researched, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (name, name_src, m["lane"], m["segment"], m["area"], cuisine,
             s["final_url"] if site_ok else None, "pending", s["collected_at"] if s else None, now))
        bid = cur.lastrowid
        conn.execute("UPDATE sample_members SET business_id=? WHERE member_id=?", (bid, mid))
        wsrc = name_src if site_ok else None

        # ---- brand group & location count ----
        stated = (rec.get("locations") or {}).get("stated")
        found = m["group_locations_found"] or 1
        own = brand_ownership(name, ownership)
        if m["member_type"] == "group" or (stated and stated > 1):
            n = stated or found
            size = "single" if n <= 1 else "small_group" if n <= 5 else "regional_group" if n <= 15 else "excluded_chain"
            gid = conn.execute("INSERT INTO brand_groups (name, location_count, size_class, location_count_source_id, "
                               "notes) VALUES (?,?,?,?,?)",
                               (name, n, size, wsrc if stated else None,
                                "stated on own website" if stated else "lower bound: locations found by Google search"
                                )).lastrowid
            conn.execute("UPDATE businesses SET group_id=? WHERE business_id=?", (gid, bid))
            sig(bid, "location_count", n, "verified" if stated else "partially_verified",
                "ai" if stated else "rule", wsrc if stated else None, (rec.get("locations") or {}).get("excerpt"),
                None if stated else "Lower bound from search results; not yet confirmed on brand website")
        else:
            sig(bid, "location_count", 1, "partially_verified", "rule", None, None,
                "Single location found by search; no other locations observed")

        if own:
            sig(bid, "ownership_model", own["ownership_model"], own["evidence_status"], "human", None, None,
                own["notes"])
        elif (rec.get("franchising") or {}).get("value") == "present":
            sig(bid, "ownership_model", "franchise", "verified", "ai", wsrc, rec["franchising"]["excerpt"])

        # ---- new opening ----
        if lic and m["lane"] == "new_opening":
            lsrc = source(lic["source_url"], "licence_open_data", lic["first_seen"], "Open government data")
            sig(bid, "new_opening", f"licence {lic['status'] or 'listed'} {lic['issued_date'] or lic['application_date'] or ''}".strip(),
                "verified", "rule", lsrc, None, "Licence record is evidence of an application or approval, "
                "not proof the restaurant is open")
            if lic["employees"]:
                sig(bid, "employees_licence", lic["employees"], "verified", "rule", lsrc)

        # ---- website-derived signals ----
        if not site_ok:
            sig(bid, "ordering_setup", "not_observable", "not_publicly_observable", "rule", None, None,
                f"Website not collected ({(s or {}).get('status') or 'no website listed'})")
            for k in ("loyalty_program", "email_capture"):
                sig(bid, k, "not_observable", "not_publicly_observable", "rule")
        else:
            o = rec.get("ordering", {})
            setup = o.get("setup") or (s.get("ordering") or {}).get("setup") or "unclear"
            sig(bid, "ordering_setup", setup,
                "verified" if o.get("excerpt") else ("not_publicly_observable" if setup == "not_observable"
                                                    else "unconfirmed"),
                "ai" if o else "rule", wsrc, o.get("excerpt"), rec.get("interpretation"))
            if o.get("platform"):
                sig(bid, "ordering_platform", o["platform"], "verified", "rule", wsrc, None,
                    "Detected from links or page markers")
            mk = sorted({p for p, v in s["providers"].items() if v["category"] == "delivery_marketplace"})
            sig(bid, "delivery_marketplace_links", ";".join(mk) if mk else "not_found",
                "verified" if mk else "unconfirmed", "rule", wsrc)
            for k in ("loyalty_program", "email_capture"):
                # ai_review_v1 stores loyalty under "loyalty" (fix 2026-11-27: was silently ignored before v1.2)
                v = rec.get(k) or (rec.get("loyalty") if k == "loyalty_program" else None) or {}
                kw = (s.get("keywords") or {}).get("loyalty_program" if k == "loyalty_program" else "email_signup")
                if v.get("value"):
                    st = "verified" if v.get("excerpt") else "unconfirmed"
                    sig(bid, k, v["value"], st, "ai", wsrc, v.get("excerpt"))
                elif kw:
                    sig(bid, k, "present", "partially_verified", "rule", wsrc, kw["excerpt"][:200])
                else:
                    sig(bid, k, "not_found", "unconfirmed", "rule", wsrc)
            app = bool(s.get("app_links")) or (rec.get("app") or {}).get("value") == "present"
            sig(bid, "branded_app", "present" if app else "not_found", "verified" if app else "unconfirmed",
                "rule", wsrc)
            sig(bid, "owner_customer", "yes" if "owner" in s["providers"] else "no", "verified", "rule", wsrc)
            ps = DATA_RAW / "websites" / str(mid) / "pagespeed.json"
            if ps.exists():
                p = json.loads(ps.read_text(encoding="utf-8"))
                psrc = source(f"pagespeed:mobile:{p['url']}", "pagespeed", p["measured_at"])
                sig(bid, "pagespeed_mobile", p["performance_score"], "verified", "rule", psrc, None,
                    f"Lighthouse {p.get('lighthouse_version')} mobile")

        if m["lane"] == "baseline" and "national chain" in (m["selection_reason"] or ""):
            flags.setdefault(mid, []).append("national_chain")   # config/chains.yaml, as screened in other lanes
        for f in rec.get("flags", []) + flags.get(mid, []):
            sig(bid, "flag", f, "partially_verified", "ai" if f in rec.get("flags", []) else "human", wsrc)

    apply_verdicts(conn)
    conn.commit()
    print("businesses:", [tuple(r) for r in conn.execute("SELECT lane, COUNT(*) FROM businesses GROUP BY lane")])
    print("signals:", [tuple(r) for r in conn.execute("SELECT evidence_status, COUNT(*) FROM signals GROUP BY 1")])


if __name__ == "__main__":
    main()
