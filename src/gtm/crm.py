"""One interface over the CRMs the pipeline writes to.

The pipeline speaks one vocabulary: company properties named as in config/hubspot.yaml (name, domain, city, address,
description, ra_*), and HubSpot-style search filters. Each CRM client implements the methods below in that
vocabulary and translates to its own model: HubSpot companies as-is; Salesforce Leads via config/salesforce.yaml.

Which CRMs a run writes to comes from the CRMS setting (comma-separated, default "hubspot"):

    CRMS=hubspot,salesforce python -m src.gtm.pipeline --dry-run

Copy records that already exist in one CRM into another (no re-analysis, no Claude calls):

    python -m src.gtm.crm copy hubspot salesforce --dry-run
    python -m src.gtm.crm copy hubspot salesforce
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Protocol


class CRMError(RuntimeError):
    """Any CRM API failure. status follows HTTP: 404 missing, 409 duplicate, 403 not allowed."""

    def __init__(self, crm: str, status: int, body: str):
        super().__init__(f"{crm} {status}: {body[:300]}")
        self.status = status


def is_full(e: CRMError) -> bool:
    """The CRM refused a create because the account is at its record or storage limit (HubSpot's free CRM: 1,000
    companies, answered with 402; Salesforce: STORAGE_LIMIT_EXCEEDED). Not a bug: the run carries on without it."""
    text = str(e)
    return e.status == 402 or "exceeded the limit" in text or "STORAGE_LIMIT_EXCEEDED" in text


def waiting_names(value: str | None = None) -> set[str]:
    """CRMs that also keep licences still waiting for a website (WAITING_CRMS, default salesforce). The others only
    get companies whose website was found, so a capped CRM (HubSpot free: 1,000 companies) holds workable accounts.
    The waiting list must live in a CRM because the weekly job has no disk."""
    raw = value if value is not None else os.environ.get("WAITING_CRMS", "salesforce")
    return {n.strip().lower() for n in raw.split(",") if n.strip()}


class CRM(Protocol):
    name: str
    calls: int

    def get_company_by(self, prop: str, value: str, props: list[str]) -> dict | None:
        """Read by a unique property; {'id', 'properties'} or None. Must see records created a moment ago."""

    def find_company(self, prop: str, value: str, props: list[str]) -> dict | None:
        """Look up by any property; raise CRMError(409) when more than one record matches."""

    def search_companies(self, filter_groups: list[list[dict]], props: list[str], max_results: int = 500) -> list[dict]:
        """(group1 OR group2 ...), each group ANDed filters {propertyName, operator, value}.
        Operators used: EQ, LT, HAS_PROPERTY, NOT_HAS_PROPERTY. Datetime LT values are epoch milliseconds."""

    def create_company(self, props: dict) -> dict:
        """Create; returns {'id': ...}. CRMError(409) if a unique property already exists."""

    def update_company(self, company_id: str, props: dict) -> dict: ...

    def create_note(self, company_id: str, body_html: str, when: str) -> dict:
        """Attach a note to the record. CRMError(403) when the integration may not write notes."""


NAMES = ("hubspot", "salesforce")


def open_crm(name: str) -> CRM:
    if name == "hubspot":
        from .hubspot import HubSpot
        return HubSpot()
    if name == "salesforce":
        from .salesforce import Salesforce
        return Salesforce()
    raise ValueError(f"unknown CRM {name!r}; choose from {', '.join(NAMES)}")


def configured(value: str | None = None) -> list[str]:
    names = [n.strip().lower() for n in (value or os.environ.get("CRMS") or "hubspot").split(",") if n.strip()]
    bad = [n for n in names if n not in NAMES]
    if bad or not names:
        raise ValueError(f"CRMS must list one or more of {', '.join(NAMES)}; got {value or os.environ.get('CRMS')!r}")
    return list(dict.fromkeys(names))


def open_all(value: str | None = None) -> list[CRM]:
    """Every configured CRM, opened up front so a missing key fails before any work is done."""
    return [open_crm(n) for n in configured(value)]


def calls_text(crms: list[CRM]) -> str:
    return ", ".join(f"{c.calls} {LABEL[c.name]} calls" for c in crms)


LABEL = {"hubspot": "HubSpot", "salesforce": "Salesforce"}

COPY_PROPS = ["name", "domain", "city", "address", "description", "ra_fit_score", "ra_tier", "ra_confidence",
              "ra_ordering", "ra_retention_signals", "ra_analysis_status", "ra_last_analyzed", "ra_model_version",
              "ra_sync_key", "ra_licence_id", "ra_licence_date", "ra_brief_summary"]
# Not copied: ra_brief_hash / ra_brief_updated, so the target gets its own brief (with a note) on the next brief run.


def copy(src: CRM, dst: CRM, dry_run: bool = False, limit: int = 1000) -> dict:
    """Upsert every pipeline record (has ra_sync_key) from src into dst, matched on ra_sync_key. Fills only fields
    that are empty in dst, so edits made in dst are kept."""
    rows = src.search_companies([[{"propertyName": "ra_sync_key", "operator": "HAS_PROPERTY"}]], COPY_PROPS, limit)
    counts: dict[str, int] = {}
    for r in rows:
        p = {k: v for k, v in r["properties"].items() if k in COPY_PROPS and v not in (None, "")}
        key = p["ra_sync_key"]
        try:
            have = dst.get_company_by("ra_sync_key", key, COPY_PROPS)
            if have is None:
                action = "create"
                if not dry_run:
                    dst.create_company(p)
            else:
                fill = {k: v for k, v in p.items() if not have["properties"].get(k)}
                action = "fill" if fill else "same"
                if fill and not dry_run:
                    dst.update_company(have["id"], fill)
        except CRMError as e:
            action = "failed"
            print(f"  {key}: {str(e)[:200]}")
        counts[action] = counts.get(action, 0) + 1
    return counts


def main(argv: list[str] | None = None) -> int:
    from dotenv import load_dotenv
    from ..common.config import ROOT
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(prog="python -m src.gtm.crm", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["copy"])
    ap.add_argument("source", choices=NAMES)
    ap.add_argument("target", choices=NAMES)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.source == a.target:
        ap.error("source and target must differ")
    src, dst = open_crm(a.source), open_crm(a.target)
    counts = copy(src, dst, a.dry_run)
    print(f"copy {a.source} -> {a.target}{' (dry run)' if a.dry_run else ''}: {counts or 'nothing to copy'}; "
          f"{calls_text([src, dst])}")
    return 1 if counts.get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
