"""Weekly job: new restaurant licences -> website found and checked -> analysed and scored -> CRM.

    python -m src.gtm.pipeline --dry-run          # everything except the HubSpot writes
    python -m src.gtm.pipeline                    # default: licences from the last 45 days, up to 40 new ones
    python -m src.gtm.pipeline --queue            # companies given a website in HubSpot since the last run
    python -m src.gtm.pipeline --established 500 --cities vancouver --no-briefs   # outreach test control group
    python -m src.gtm.pipeline --recheck-only --recheck-days 0 --dry-run   # re-search every needs_website record

Stateless, so it can run as a Railway cron job with no disk: licences are fetched into an in-memory database each
run, and the CRM's unique ra_sync_key ('licence:<record id>') is what stops a licence being added twice.

CRMs: HubSpot by default; set CRMS=hubspot,salesforce to write to both (src/gtm/crm.py). A licence missing from
any of them is processed once and written to each one that lacks it, so adding a CRM backfills it.

Where records go: a company whose website was found goes to every CRM. A licence still waiting for a website goes
only to the waiting-list CRMs (WAITING_CRMS, default salesforce), which the weekly re-check reads; when its website
turns up, it is created in the other CRMs too. So HubSpot (free plan: 1,000 companies) holds workable accounts only.
A CRM at its record limit is skipped for the rest of the run with a warning, not counted as a failure, so the job
doesn't exit with an error (and Railway doesn't restart it) just because a CRM is full.

Websites are found by guessing domains, then (with BRAVE_API_KEY) by web search, with Claude (ANTHROPIC_API_KEY)
deciding only the cases the rules can't. Each newly scored company then gets an account brief (src/brief/). Records still waiting for a website are searched again each week once
their last check is RECHECK_DAYS old, since many restaurants put a site up after they open.

Cities that publish licence dates use them; the others (Burnaby, Surrey, Township of Langley, Delta) count a licence
as new when it isn't in a committed baseline list (see src/licences/new_openings.py). A licence without a trade
name is skipped when its legal name doesn't look like a company: those can be a sole proprietor's own name.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import uuid
from datetime import date, datetime, timedelta, timezone

from dotenv import load_dotenv

from ..collection.websites import SiteCollector
from ..common.config import ROOT, load_yaml
from ..common.db import connect
from ..discovery.screen import chain_match
from ..licences.new_openings import UNDATED, candidates, established, load_baseline, undated_candidates
from ..licences.run import run as fetch_licences
from .domains import CITY_LABEL, find_website
from .crm import CRM, CRMError, calls_text, is_full, open_all, waiting_names
from .search import SearchUnavailable
from .sync import analyze_url, log_conn, upsert

DATED_CITIES = ["vancouver", "coquitlam", "new_westminster", "port_moody", "maple_ridge", "calgary", "edmonton",
                "toronto"]
CORPORATE = re.compile(r"\b(ltd|inc|corp|corporation|limited|llp|co)\b\.?|\d{6,}", re.I)


RECHECK_DAYS = 28
DEFAULT_LOOKBACK = 45
MAX_LOOKBACK = 365            # the city feeds are downloaded 400 days back (recent_days in licence_sources.yaml)


def lookback_days(value: str | int | None = None) -> int:
    """How many days back a licence counts as a new opening: --days, else the LOOKBACK_DAYS setting, else 45."""
    raw = value if value not in (None, "") else os.environ.get("LOOKBACK_DAYS") or DEFAULT_LOOKBACK
    try:
        days = int(raw)
    except ValueError:
        raise ValueError(f"LOOKBACK_DAYS must be a whole number of days, got {raw!r}") from None
    if not 1 <= days <= MAX_LOOKBACK:
        raise ValueError(f"look-back must be 1-{MAX_LOOKBACK} days, got {days}")
    return days


def tried_text(tried: list) -> str:
    return ", ".join(d.removeprefix("search:") for d, _ in tried if d != "claude") or "none (name too generic)"


def needs_website_result(r: dict, tried: list) -> dict:
    """An analyzer-shaped result for a licence whose website couldn't be confirmed."""
    guesses = tried_text(tried)
    return {"status": "needs_website", "scoring_model": None,
            "note": (f"Found from {CITY_LABEL.get(r['city'], r['city']).title()} business licence {r['licence_id']} "
                     f"({r['rule']}). No website confirmed; domains tried: {guesses}. "
                     "Add the restaurant's website in the Company domain field and the next run will analyse it.")}


def licence_date(r: dict) -> str | None:
    """The licence's most recent date (issued or applied), YYYY-MM-DD."""
    ds = [d[:10] for d in (r.get("issued_date"), r.get("application_date")) if d and re.match(r"\d{4}-\d\d-\d\d", d)]
    return max(ds) if ds else None


def interleave(cands: list[dict]) -> list[dict]:
    """Take turns between cities, newest licence first within each, so the per-run limit can't be used up by one
    city's backlog (Vancouver's used to fill every run, so the other cities were never reached)."""
    by_city: dict[str, list[dict]] = {}
    for r in sorted(cands, key=lambda r: licence_date(r) or "", reverse=True):
        by_city.setdefault(r["city"], []).append(r)
    out, queues = [], list(by_city.values())
    while queues:
        out += [q.pop(0) for q in queues]
        queues = [q for q in queues if q]
    return out


def as_list(crms) -> list[CRM]:
    return list(crms) if isinstance(crms, (list, tuple)) else [crms]


def upsert_all(crms: list[CRM], result: dict, dry_run: bool, full: set | None = None, **kw) -> dict:
    """upsert() into each CRM not already known to be full. A CRM that refuses because it is at its limit is added to
    full and skipped. Returns the first written CRM's result, every CRM's record id under 'ids', and the CRMs
    skipped as full under 'full'; outcome 'crm_full' when nothing could be written."""
    full = set() if full is None else full
    outs, skipped = [], []
    for c in crms:
        if c.name in full:
            skipped.append(c.name)
            continue
        try:
            outs.append((c.name, upsert(c, result, dry_run=dry_run, **kw)))
        except CRMError as e:
            if not is_full(e):
                raise
            full.add(c.name)
            skipped.append(c.name)
    if not outs:
        return {"outcome": "crm_full", "full": skipped}
    return {**outs[0][1], "ids": ";".join(f"{n}:{o['hubspot_id']}" for n, o in outs if o.get("hubspot_id")),
            "full": skipped}


def process(crms, r: dict, fetch, dry_run: bool, search=None, judge=None, full: set | None = None,
            waiting: set[str] | None = None) -> dict:
    """One licence. full: CRMs found to be at their limit this run (shared, updated here). waiting: names of the
    CRMs that keep licences still waiting for a website (default: waiting_names())."""
    lic, name = r["record_id"], r["display_name"]
    full = set() if full is None else full
    waiting = waiting_names() if waiting is None else waiting
    if not r.get("trade_name") and not CORPORATE.search(r.get("name") or ""):
        return {"licence": lic, "outcome": "skipped_possible_personal_name"}
    lic_date = licence_date(r)
    missing, on_waiting_list = [], False
    for crm in as_list(crms):
        have = crm.get_company_by("ra_sync_key", f"licence:{lic}", ["ra_analysis_status", "ra_licence_date"])
        if have is None:
            missing.append(crm)
            continue
        on_waiting_list |= have["properties"].get("ra_analysis_status") == "needs_website"
        if lic_date and not have["properties"].get("ra_licence_date") and not dry_run:
            crm.update_company(have["id"], {"ra_licence_date": lic_date})      # backfill for older records
    if not missing:
        return {"licence": lic, "outcome": "already_in_crm"}
    if on_waiting_list:
        return {"licence": lic, "outcome": "already_in_crm"}       # the re-check looks for its website on schedule
    if all(c.name in full for c in missing):
        return {"licence": lic, "outcome": "crm_full"}             # nowhere to put it: skip the searches
    city = CITY_LABEL.get(r["city"], r["city"]).title()
    site = find_website(name, r["city"], r.get("address"), fetch, search, judge)
    extra = {"address": r.get("address"), "ra_licence_date": lic_date, "ra_lane": r.get("lane", "new_opening")}
    if site["url"]:
        result = analyze_url(site["url"])
        out = upsert_all(missing, result, dry_run, full, licence_id=lic, name=name, city=city, extra=extra)
        return {"licence": lic, "url": site["url"], "why": site["reason"], "how": site.get("how"),
                "fit": (result.get("summary") or {}).get("fit_score"), **out,
                "outcome": out.get("outcome") or f"website_{result['status']}"}
    targets = [c for c in missing if c.name in waiting]
    if not targets:      # no waiting-list CRM configured: tried again on later runs while the licence is still new
        return {"licence": lic, "outcome": "needs_website_not_stored"}
    result = needs_website_result(r, site["tried"])
    out = upsert_all(targets, result, dry_run, full, licence_id=lic, name=name, city=city,
                     extra={**extra, "description": result["note"]})
    return {"licence": lic, **out, "outcome": out.get("outcome") or "needs_website"}


QUEUE_FILTERS = [
    # a licence record that was waiting for a website, and someone has now added one
    [{"propertyName": "ra_analysis_status", "operator": "EQ", "value": "needs_website"},
     {"propertyName": "domain", "operator": "HAS_PROPERTY"}],
    # a company a rep added by hand with a domain, never analysed
    [{"propertyName": "ra_analysis_status", "operator": "NOT_HAS_PROPERTY"},
     {"propertyName": "domain", "operator": "HAS_PROPERTY"}],
]


# Sample records the CRMs create on signup (HubSpot adds a "HubSpot" company): never restaurants.
VENDOR_SAMPLE_DOMAINS = {"hubspot.com", "salesforce.com"}


def memo(fn):
    """fn with results kept for the rest of the run, so a site in two CRMs is analysed (or searched) once."""
    cache: dict = {}

    def wrapped(*args):
        if args not in cache:
            cache[args] = fn(*args)
        return cache[args]
    return wrapped


def run_queue(hs: CRM, limit: int, dry_run: bool, analyze=None) -> dict:
    """Analyse companies that have a website in the CRM but no analysis yet."""
    analyze = analyze or analyze_url
    todo = hs.search_companies(QUEUE_FILTERS, ["name", "domain", "ra_licence_id", "ra_analysis_status"], limit)
    counts: dict[str, int] = {}
    for c in todo:
        p = c["properties"]
        if (p.get("domain") or "").lower().removeprefix("www.") in VENDOR_SAMPLE_DOMAINS:
            counts["skipped_vendor_sample"] = counts.get("skipped_vendor_sample", 0) + 1
            continue
        result = analyze("https://" + p["domain"])
        try:
            out = upsert(hs, result, licence_id=p.get("ra_licence_id") or None, dry_run=dry_run)
            key = f"analysed_{result['status']}"
        except (CRMError, ValueError) as e:
            out, key = {"error": str(e)}, "failed"
        counts[key] = counts.get(key, 0) + 1
        print(f"  queue {p.get('name') or p['domain']:<34} {p['domain']:<28} {result['status']:<20} "
              f"{(result.get('summary') or {}).get('fit_score') or ''} {out.get('error') or ''}")
    return counts


def recheck_filters(days: int) -> list:
    cutoff = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp() * 1000)
    return [[{"propertyName": "ra_analysis_status", "operator": "EQ", "value": "needs_website"},
             {"propertyName": "domain", "operator": "NOT_HAS_PROPERTY"},
             {"propertyName": "ra_last_analyzed", "operator": "LT", "value": str(cutoff)}]]


def new_fetch():
    """A fresh guarded fetcher per licence (a shared one would run out of time budget after the first few). The
    budget is larger than the live app's 35 seconds and each request shorter: nobody is waiting on the page, and
    one or two dead guessed domains used to use up the time meant for the search results."""
    from api.main import GuardedSession
    return SiteCollector(GuardedSession(budget=90.0, per_request=6.0), {}).fetch


def run_recheck(hs: CRM, make_fetch, search, judge, days: int, limit: int, dry_run: bool, analyze=None,
                found: dict | None = None, others: list | None = None, full: set | None = None) -> dict:
    """Look again for the website of licence records still marked needs_website. found: per-run cache of
    find_website results by licence id, shared across CRMs. others: the remaining CRMs; a record whose website is
    found is created in any of them that lacks it (they don't hold waiting records)."""
    analyze, found = analyze or analyze_url, {} if found is None else found
    full = set() if full is None else full
    todo = hs.search_companies(recheck_filters(days), ["name", "address", "city", "ra_licence_id", "ra_lane",
                                                       "ra_licence_date"], limit)
    chains = load_yaml("chains")["chains"]
    counts: dict[str, int] = {}
    for c in todo:
        p, lic = c["properties"], c["properties"].get("ra_licence_id")
        if not lic or ":" not in lic:
            continue
        if chain_match(p["name"], chains):        # brands added to the chain list after the record was created
            counts["skipped_chain"] = counts.get("skipped_chain", 0) + 1
            continue
        if lic not in found:
            try:
                found[lic] = find_website(p["name"], lic.split(":")[0], p.get("address"), make_fetch(), search, judge)
            except SearchUnavailable:          # not stamped as checked, so it stays due for the next run
                counts["search_unavailable"] = counts.get("search_unavailable", 0) + 1
                continue
        site = dict(found[lic])
        try:
            if site["url"]:
                result = analyze(site["url"])
                key = f"found_by_{site['how']}_{result['status']}"
            else:
                result, key = {"status": "needs_website", "scoring_model": None}, "still_needs_website"
            upsert(hs, result, licence_id=lic, dry_run=dry_run)      # also stamps the check time
            if site["url"] and others:
                lacking = [o for o in others if o.get_company_by("ra_sync_key", f"licence:{lic}", ["name"]) is None]
                city = p.get("city") or CITY_LABEL.get(lic.split(":")[0], lic.split(":")[0]).title()
                extra = {"address": p.get("address"), "ra_licence_date": p.get("ra_licence_date"),
                         "ra_lane": p.get("ra_lane")}
                if lacking and upsert_all(lacking, result, dry_run, full, licence_id=lic, name=p["name"], city=city,
                                          extra=extra).get("outcome") == "crm_full":
                    key += "_crm_full"
        except (CRMError, ValueError) as e:
            key = "failed"
            site["reason"] = str(e)
        counts[key] = counts.get(key, 0) + 1
        print(f"  recheck {p['name'][:32]:<32} {key:<28} {site['url'] or ''}  [{site['reason'][:90]}]")
    return counts


def finders(use_search: bool, use_llm: bool):
    """Search and judge, each only when its key is set (and not switched off), so the job degrades gracefully."""
    from .search import BraveSearch, ClaudeJudge
    search = BraveSearch() if use_search and os.environ.get("BRAVE_API_KEY") else None
    judge = ClaudeJudge() if search and use_llm and os.environ.get("ANTHROPIC_API_KEY") else None
    return search, judge


def main(argv=None) -> int:
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--queue", action="store_true",
                    help="only analyse companies given a website in the CRM (the frequent job); skip licences")
    ap.add_argument("--days", type=int, help=f"look-back window in days (default: LOOKBACK_DAYS or {DEFAULT_LOOKBACK})")
    ap.add_argument("--since", help="exact cutoff date (ISO); overrides --days")
    ap.add_argument("--limit", type=int, default=60, help="max new licences (or queued companies) per run")
    ap.add_argument("--cities", nargs="*", default=DATED_CITIES + UNDATED)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--recheck-only", action="store_true", help="skip new licences; only re-search waiting records")
    ap.add_argument("--recheck-days", type=int, default=RECHECK_DAYS,
                    help="re-search needs_website records last checked at least this many days ago (0 = all)")
    ap.add_argument("--no-search", action="store_true", help="guess domains only (the old behaviour)")
    ap.add_argument("--no-llm", action="store_true", help="search, but leave unclear cases for a person")
    ap.add_argument("--no-briefs", action="store_true", help="skip account briefs for newly scored companies")
    ap.add_argument("--established", type=int, metavar="N",
                    help="instead of new licences: a fixed random sample of N established Vancouver restaurants")
    ap.add_argument("--crms", help="override the CRMS setting, e.g. hubspot,salesforce")
    a = ap.parse_args(argv)
    a.since = a.since or (date.today() - timedelta(days=lookback_days(a.days))).isoformat()

    crms = open_all(a.crms)               # fail on a missing key before any download
    analyze = memo(analyze_url)
    print(f"crms: {', '.join(c.name for c in crms)}")

    if a.queue:
        counts: dict[str, int] = {}
        for crm in crms:
            for k, v in run_queue(crm, a.limit, a.dry_run, analyze).items():
                counts[k] = counts.get(k, 0) + v
        print(f"queue{' (dry run)' if a.dry_run else ''}: {counts or 'nothing waiting'}; {calls_text(crms)}")
        return 1 if counts.get("failed") else 0

    run_id, log = uuid.uuid4().hex[:12], log_conn()
    search, judge = finders(not a.no_search, not a.no_llm)
    print(f"website finder: guesses{' + search' if search else ''}{' + Claude' if judge else ''}")
    found: dict = {}

    def usage() -> str:
        return (f"{calls_text(crms)}, {search.calls if search else 0} searches, "
                f"{judge.calls if judge else 0} Claude calls")

    full: set[str] = set()

    def recheck_all() -> dict:
        out: dict[str, int] = {}
        for crm in crms:
            others = [c for c in crms if c is not crm]
            for k, v in run_recheck(crm, new_fetch, search, judge, a.recheck_days, a.limit, a.dry_run, analyze,
                                    found, others, full).items():
                out[k] = out.get(k, 0) + v
        return out

    if a.recheck_only:
        counts = recheck_all()
        print(f"recheck{' (dry run)' if a.dry_run else ''}: {counts or 'nothing due'}; {usage()}")
        return 1 if counts.get("failed") else 0

    conn = connect(":memory:")
    health = fetch_licences(a.cities, conn, snapshot=False)
    for h in health:
        print(f"licences {h['city']:<16} {h['status']:<6} rows={h.get('rows', '-')} {h.get('detail', '')}")
    if all(h["status"] == "ERROR" for h in health):
        print("every licence source failed; stopping")
        return 2
    chains = load_yaml("chains")["chains"]
    if a.established:
        cands = [dict(r, lane="established") for r in established(conn, chains, a.established)]
        print(f"{len(cands)} established Vancouver restaurants (random sample)")
    else:
        cands = interleave(candidates(conn, a.since, chains) + undated_candidates(conn, load_baseline(), chains))
        print(f"{len(cands)} new-opening candidates since {a.since}")

    counts: dict[str, int] = {}
    processed = 0
    for r in cands:
        if processed >= a.limit or full >= {c.name for c in crms}:
            counts["deferred_to_next_run"] = counts.get("deferred_to_next_run", 0) + 1
            continue
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            res = process(crms, r, new_fetch(), a.dry_run, search, judge, full)
        except SearchUnavailable as e:         # nothing recorded; the licence is tried again next run
            res = {"licence": r["record_id"], "outcome": "search_unavailable", "error": str(e)}
        except (CRMError, ValueError) as e:
            res = {"licence": r["record_id"], "outcome": "failed", "error": str(e)}
        counts[res["outcome"]] = counts.get(res["outcome"], 0) + 1
        if res["outcome"] not in ("already_in_crm", "skipped_possible_personal_name", "crm_full"):
            processed += 1
            print(f"  {res['licence']:<24} {r['display_name'][:32]:<32} {res['outcome']:<18} "
                  f"{res.get('url') or ''} {res.get('fit') or ''} {res.get('error') or ''}")
        log.execute("INSERT INTO sync_log VALUES (?,?,?,?,?,?,?,?)",
                    (run_id, at, res["licence"], res.get("action", res["outcome"]), res.get("ids") or res.get("hubspot_id"),
                     "dry_run" if a.dry_run else ("error" if res["outcome"] == "failed" else "ok"),
                     res["outcome"], res.get("error")))
        log.commit()
    rc = recheck_all() if search else {}
    bc, writer = {}, None
    if judge and not a.no_briefs and not search.out_of_credit:      # same key as the judge; briefs for companies scored this run or due again
        from ..brief.run import BRIEF_DAYS, BriefWriter, MemoWriter, pack, run_briefs
        writer = BriefWriter(pack("restaurant"))
        once, searched = MemoWriter(writer), memo(search) if search else None    # one brief per company per run
        for crm in crms:
            for k, v in run_briefs(crm, once, new_fetch, searched, analyze, BRIEF_DAYS, a.limit, a.dry_run).items():
                bc[k] = bc.get(k, 0) + v
    print(f"run {run_id}{' (dry run)' if a.dry_run else ''}: {counts}; recheck: {rc or 'nothing due'}; "
          f"briefs: {bc or 'none due'}; {usage()}{f' + {writer.calls} brief calls' if writer else ''}")
    for name in sorted(full):
        print(f"WARNING: {name} is at its record limit; new records were not created there this run. "
              "Archive records or raise the limit (not counted as a failure).")
    if counts.get("search_unavailable") or rc.get("search_unavailable"):
        print("WARNING: web search was unavailable for some licences (check the Brave credit balance). "
              "They were left for the next run (not counted as a failure).")
    return 1 if counts.get("failed") or rc.get("failed") or bc.get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
