"""Analyse restaurant websites and upsert the results into HubSpot companies.

    python -m src.gtm.sync --setup                       # create the custom properties (safe to re-run)
    python -m src.gtm.sync https://meneds.ca/ --dry-run  # show what would be written, write nothing
    python -m src.gtm.sync https://meneds.ca/            # analyse and write

Identity: ra_sync_key ("licence:<id>" or "domain:<domain>") is a unique property, read directly (not via search,
whose index lags writes). Hand-made companies are found by search on licence id or domain and adopted. Two
search matches stop the sync instead of guessing. Only changed properties are sent; actions go to database/gtm.db.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import uuid
from datetime import datetime, timezone

from dotenv import load_dotenv

from ..common.config import ROOT
from .crm import CRMError
from .hubspot import HubSpot
from .mapping import changed, domain_of, to_properties

LOG_DB = ROOT / "database" / "gtm.db"
READ_PROPS = ["name", "domain", "city", "address", "description", "ra_fit_score", "ra_tier", "ra_confidence", "ra_ordering", "ra_sync_key",
              "ra_retention_signals", "ra_analysis_status", "ra_model_version", "ra_licence_id", "ra_business_email"]


def log_conn(path=LOG_DB) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE IF NOT EXISTS sync_log (
        run_id TEXT, at TEXT, key TEXT, action TEXT, hubspot_id TEXT, status TEXT, changed TEXT, error TEXT)""")
    return conn


def analyze_url(url: str) -> dict:
    """Run the analysis in-process and return the API's JSON shape."""
    from api.main import GuardedSession, SCORING_MODEL, flatten
    from src.live.analyze import analyze, normalise_url
    from src.live.score import live_score
    url = normalise_url(url)
    rep, _ = analyze(url, False, GuardedSession())
    out = {"status": rep.status, "input_url": url, "final_url": rep.final_url, "site_name": rep.site_name,
           "scoring_model": SCORING_MODEL}
    if rep.status == "ok":
        sc = live_score(rep)
        out.update(pages_read=rep.pages, summary=flatten(rep, sc), score=sc, signals=rep.to_dict()["signals"])
    return out


def find(hs, key: str, licence_id: str | None, dom: str | None) -> dict | None:
    """Sync key first (direct read, sees brand-new records), then search for hand-made records."""
    hit = hs.get_company_by("ra_sync_key", key, READ_PROPS)
    if hit is None and licence_id:
        hit = hs.find_company("ra_licence_id", licence_id, READ_PROPS)
    if hit is None and dom:
        hit = hs.find_company("domain", dom, READ_PROPS)
    return hit


def upsert(hs, result: dict, *, licence_id: str | None = None, name: str | None = None,
           city: str | None = None, extra: dict | None = None, dry_run: bool = False) -> dict:
    """Create or update one company in any CRM (src/gtm/crm.py). Returns {action, hubspot_id, changed}; hubspot_id
    is the record id in whichever CRM hs is.

    extra: further properties (e.g. address) written on create, and on update only where the field is empty, so
    edits a rep made in HubSpot are never overwritten."""
    extra = {k: v for k, v in (extra or {}).items() if v not in (None, "")}
    dom = domain_of(result.get("final_url") or result.get("input_url"))
    if not (licence_id or dom):
        raise ValueError("need a licence id or a website to identify the company")
    key = f"licence:{licence_id}" if licence_id else f"domain:{dom}"
    props = to_properties(result)
    current = find(hs, key, licence_id, dom)
    if current is None:
        new = {**extra, **props, "domain": dom, "name": name or result.get("site_name") or dom, "city": city,
               "ra_licence_id": licence_id, "ra_sync_key": key}
        new = {k: v for k, v in new.items() if v not in (None, "")}
        if dry_run:
            return {"action": "create", "hubspot_id": None, "changed": sorted(new)}
        try:
            created = hs.create_company(new)
            return {"action": "create", "hubspot_id": created.get("id"), "changed": sorted(new)}
        except CRMError as e:
            if e.status != 409:          # 409: another run created it meanwhile; fall through and update it
                raise
            current = hs.get_company_by("ra_sync_key", key, READ_PROPS)
            if current is None:
                raise
    cur = current["properties"]
    delta = changed(cur, props)
    if dom and not cur.get("domain"):
        delta["domain"] = dom
    if not cur.get("ra_sync_key"):
        delta["ra_sync_key"] = key        # adopt a company someone created by hand
    delta.update({k: v for k, v in extra.items() if k not in props and not cur.get(k)})
    if not delta:
        if not dry_run:   # still record that it was checked
            hs.update_company(current["id"], {"ra_last_analyzed": props["ra_last_analyzed"]})
        return {"action": "unchanged", "hubspot_id": current["id"], "changed": []}
    if not dry_run:
        hs.update_company(current["id"], {**delta, "ra_last_analyzed": props["ra_last_analyzed"]})
    return {"action": "update", "hubspot_id": current["id"], "changed": sorted(delta)}


def main() -> None:
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("urls", nargs="*")
    ap.add_argument("--setup", action="store_true", help="create missing custom properties")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    hs = HubSpot()
    if a.setup:
        made = hs.ensure_properties(dry_run=a.dry_run)
        print(("would create: " if a.dry_run else "created: ") + (", ".join(made) or "nothing (all exist)"))
    run_id, conn = uuid.uuid4().hex[:12], log_conn()
    for url in a.urls:
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            result = analyze_url(url)
            out = upsert(hs, result, dry_run=a.dry_run)
            status, err = ("dry_run" if a.dry_run else "ok"), None
            print(f"{url}: {out['action']} {out['hubspot_id'] or ''} analysis={result['status']} "
                  f"changed={','.join(out['changed']) or '-'}")
        except (CRMError, ValueError) as e:
            out, status, err = {"action": "failed", "hubspot_id": None, "changed": []}, "error", str(e)
            print(f"{url}: FAILED {e}")
        conn.execute("INSERT INTO sync_log VALUES (?,?,?,?,?,?,?,?)",
                     (run_id, at, url, out["action"], out["hubspot_id"], status, json.dumps(out["changed"]), err))
        conn.commit()
    print(f"run {run_id}: {hs.calls} HubSpot calls")


if __name__ == "__main__":
    main()
