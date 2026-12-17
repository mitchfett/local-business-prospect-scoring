"""Account briefs: collect facts with an industry pack, have Claude write a cited one-page brief, deliver it.

    python -m src.brief saas example.com                       # any B2B company: brief to the terminal and a file
    python -m src.brief saas example.com --facts-only          # what was collected, no Claude call
    python -m src.brief restaurant --crm hubspot --limit 5     # licence restaurants in the CRM -> notes
    python -m src.brief restaurant --crm salesforce --dry-run  # write nothing (--crm hubspot,salesforce for both)

Packs live in config/briefs/<pack>.yaml (reader, seller, stages, guidance) with a collector in src/brief/<pack>.py.
The full brief goes on the record as a note (HubSpot timeline note / Salesforce Note on the Lead), and a short
version in ra_brief_summary. A
brief is rewritten only when the facts behind it change (ra_brief_hash), and checked again every BRIEF_DAYS.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

from ..common.config import ROOT, load_yaml
from ..gtm.search import SearchUnavailable
from ..gtm.domains import CITY_LABEL
from ..gtm.crm import CRM, CRMError, calls_text, open_all
from . import restaurant, saas
from .writer import BriefWriter, summary_text, to_html, to_text

BRIEF_DAYS = 28
OUT_DIR = ROOT / "reports" / "briefs"
BRIEF_PROPS = ["name", "domain", "city", "address", "ra_licence_id", "ra_licence_date", "ra_brief_hash",
               "ra_brief_updated", "ra_last_analyzed", "ra_analysis_status"]


def pack(name: str) -> dict:
    return load_yaml(f"briefs/{name}")


def brief_filters(days: int) -> list:
    """Licence companies with a scored website and no brief yet, or a brief older than `days`."""
    cutoff = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp() * 1000)
    base = [{"propertyName": "ra_analysis_status", "operator": "EQ", "value": "ok"},
            {"propertyName": "ra_licence_id", "operator": "HAS_PROPERTY"}]
    return [base + [{"propertyName": "ra_brief_updated", "operator": "NOT_HAS_PROPERTY"}],
            base + [{"propertyName": "ra_brief_updated", "operator": "LT", "value": str(cutoff)}]]


class MemoWriter:
    """A BriefWriter that writes each set of facts once per run, so a company in two CRMs costs one Claude call."""

    def __init__(self, writer):
        self.writer, self.cache = writer, {}

    @property
    def calls(self) -> int:
        return self.writer.calls

    def __call__(self, fs):
        key = fs.fingerprint()
        if key not in self.cache:
            self.cache[key] = self.writer(fs)
        return self.cache[key]


def restaurant_facts(p: dict, make_fetch, search, analyze):
    """CRM record properties -> FactSet. Re-reads the website so the brief uses current evidence."""
    lic = p.get("ra_licence_id") or ""
    city_key = lic.split(":")[0] if ":" in lic else (p.get("city") or "").lower().replace(" ", "_")
    company = {"name": p["name"], "domain": p.get("domain"), "address": p.get("address"),
               "city": (p.get("city") or CITY_LABEL.get(city_key, city_key)).title(),
               "licence_id": lic.split(":", 1)[-1] or None, "licence_date": p.get("ra_licence_date")}
    analysis, home = None, None
    if p.get("domain"):
        analysis = analyze("https://" + p["domain"])
        fetch = make_fetch()
        r, _ = fetch(analysis.get("final_url") or f"https://{p['domain']}/")
        home = r.text if r is not None else None
        company["homepage"] = analysis.get("final_url")
    return restaurant.collect(company, analysis, home, search)


def deliver(hs: CRM, company_id: str, brief: dict, fs, pack_name: str, dry_run: bool) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    props = {"ra_brief_summary": summary_text(brief), "ra_brief_updated": now, "ra_brief_hash": fs.fingerprint()}
    if dry_run:
        return "would_write"
    try:
        hs.create_note(company_id, to_html(brief, fs, pack_name), now)
        how = "note"
    except CRMError as e:
        if e.status != 403:
            raise
        props["ra_brief_summary"] = to_text(brief, fs, pack_name)[:65000]   # no notes scope: full text in the field
        how = "property_only"
    hs.update_company(company_id, props)
    return how


def run_briefs(hs: CRM, writer, make_fetch, search, analyze, days: int, limit: int,
               dry_run: bool) -> dict:
    todo = hs.search_companies(brief_filters(days), BRIEF_PROPS, limit)
    counts: dict[str, int] = {}
    for c in todo:
        p = c["properties"]
        try:
            fs = restaurant_facts(p, make_fetch, search, analyze)
            if p.get("ra_brief_hash") == fs.fingerprint():
                key = "unchanged"
                if not dry_run:
                    hs.update_company(c["id"], {"ra_brief_updated": datetime.now(timezone.utc)
                                                .strftime("%Y-%m-%dT%H:%M:%SZ")})
            else:
                brief = writer(fs)
                key = "no_brief" if brief is None else f"written_{deliver(hs, c['id'], brief, fs, 'restaurant', dry_run)}"
                if brief is not None and dry_run:
                    print(to_text(brief, fs, "restaurant"), "\n")
        except SearchUnavailable:              # stays due, so the next run writes it with its press and job facts
            key = "search_unavailable"
        except (CRMError, ValueError) as e:
            key = "failed"
            print(f"  brief {p['name'][:32]:<32} failed: {str(e)[:200]}")
        counts[key] = counts.get(key, 0) + 1
        print(f"  brief {p['name'][:32]:<32} {key}")
    return counts


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60]


def main(argv=None) -> int:
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(prog="python -m src.brief")
    ap.add_argument("pack", choices=["restaurant", "saas"])
    ap.add_argument("domain", nargs="?", help="company website (saas pack)")
    ap.add_argument("--name", help="company name, if the homepage title doesn't give it")
    ap.add_argument("--crm", help="restaurant pack: brief licence companies in this CRM (hubspot, salesforce, "
                                  "or both comma-separated; default: the CRMS setting)")
    ap.add_argument("--hubspot", action="store_true", help="same as --crm hubspot (kept for old commands)")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--days", type=int, default=BRIEF_DAYS, help="re-check briefs older than this (0 = all)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--facts-only", action="store_true", help="print the collected facts; no Claude call")
    ap.add_argument("--no-search", action="store_true")
    a = ap.parse_args(argv)

    from ..gtm.pipeline import new_fetch
    from ..gtm.search import BraveSearch
    search = BraveSearch() if os.environ.get("BRAVE_API_KEY") and not a.no_search else None
    cfg = pack(a.pack)

    if a.pack == "restaurant":
        from ..gtm.pipeline import memo
        from ..gtm.sync import analyze_url
        crms = open_all("hubspot" if a.hubspot else a.crm)
        writer = BriefWriter(cfg)
        once, analyze, searched = MemoWriter(writer), memo(analyze_url), memo(search) if search else None
        counts: dict[str, int] = {}
        for crm in crms:
            for k, v in run_briefs(crm, once, new_fetch, searched, analyze, a.days, a.limit, a.dry_run).items():
                counts[k] = counts.get(k, 0) + v
        print(f"briefs{' (dry run)' if a.dry_run else ''}: {counts or 'nothing due'}; {calls_text(crms)}, "
              f"{search.calls if search else 0} searches, {writer.calls} Claude calls")
        return 1 if counts.get("failed") else 0

    if not a.domain:
        ap.error("give the company's website domain, e.g. python -m src.brief saas example.com")
    domain = re.sub(r"^https?://|/.*$", "", a.domain.strip()).lower().removeprefix("www.")
    fs = saas.collect(domain, a.name, new_fetch(), cfg.get("tools", []), search)
    if a.facts_only:
        for f in fs.facts:
            print(f"{f.id:>4} {f.label}: {f.value}  <{f.source}>")
        return 0
    brief = BriefWriter(cfg)(fs)
    if brief is None:
        print("no brief: the model gave no answer")
        return 1
    text = to_text(brief, fs, "saas")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"saas-{slug(fs.subject.get('name') or domain)}.md"
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"\nsaved to {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
