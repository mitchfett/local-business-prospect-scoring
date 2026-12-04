"""Restaurant pack collector: licence record + website analysis + homepage cues + web search mentions."""
from __future__ import annotations

import re

from bs4 import BeautifulSoup

from .facts import FactSet, mentions

LICENCE_SOURCE = "municipal business licence open data"
STAGE_CUES = re.compile(r"\b(coming soon|opening soon|grand opening|now open|soft opening|now hiring|"
                        r"we(?:'|’)re hiring|join our team|new location|catering)\b", re.I)
JOB_SITES = re.compile(r"(^|\.)(indeed|glassdoor|jobbank\.gc|workopolis|ziprecruiter|monster|culinaryagents|"
                       r"poachedjobs|careerbeacon|simplyhired|talent)\.", re.I)
NEWS_SITES = re.compile(r"(^|\.)(dailyhive|vancouverisawesome|scoutmagazine|straight|vancouversun|theprovince|"
                        r"globalnews|ctvnews|cbc|citynews|tricitynews|newwestrecord|mapleridgenews|eater|"
                        r"bcbusiness|vancouvermagazine|foodgressing|richmond-news|burnabynow|nsnews)\.", re.I)
SEARCH_PAGE = re.compile(r"/(search|jobs|q-[^/]*)(/|\.html|\?|$)|[?&](q|query|keywords?)=", re.I)
LISTING_SKIP = re.compile(r"(^|\.)(yelp|tripadvisor|doordash|ubereats|skipthedishes|fantuan|facebook|instagram|"
                          r"tiktok|google|opentable|restaurantguru|sluurpy|wanderlog|yellowpages|zomato)\.", re.I)


def collect(company: dict, analysis: dict | None, home_html: str | None, search=None) -> FactSet:
    """company: name, domain, city, address, licence_id, licence_date, licence_rule (any may be missing).
    analysis: analyzer result (src.gtm.sync.analyze_url shape) or None. home_html: the homepage, for stage cues."""
    fs = FactSet({k: company.get(k) for k in ("name", "domain", "city", "address")})
    name = company["name"]
    lic = company.get("licence_id")
    if lic:
        when = f", dated {company['licence_date']}" if company.get("licence_date") else ", date not recorded"
        fs.add("Business licence", f"{lic}{when}", LICENCE_SOURCE)
    fs.add("Licensed address", company.get("address"), LICENCE_SOURCE)
    if not company.get("domain"):
        fs.add("Website", "no website found yet (domain guesses and web search tried)", "website finder", kind="not_found")

    if analysis and analysis.get("status") == "ok":
        site = analysis.get("final_url") or analysis.get("input_url")
        s = analysis.get("summary") or {}
        sc = analysis.get("score") or {}
        fs.add("Fit score", f"{s.get('fit_score')} ({s.get('tier')} tier, {s.get('confidence')} confidence)",
               f"analyzer model {analysis.get('scoring_model')}")
        if sc.get("reasons"):
            fs.add("Fit score reasons", "; ".join(sc["reasons"]), f"analyzer model {analysis.get('scoring_model')}")
        fs.add("Pages read on website", len(analysis.get("pages_read") or []), site)
        for sig in (analysis.get("signals") or {}).values():
            ev = (sig.get("evidence") or [{}])[0]
            src = ev.get("url") or site
            shown = sig.get("display") or sig.get("value")
            if sig["status"] == "found":
                detail = f" ({ev['detail']})" if ev.get("detail") else ""
                fs.add(sig["label"], f"{shown}{detail}", src,
                       volatile=sig["key"] in ("pagespeed_mobile",), untrusted=bool(ev.get("detail")))
            elif sig["status"] == "not_found":
                fs.add(sig["label"], "not found on the pages read", site, kind="not_found")
            else:
                fs.add(sig["label"], "could not be checked", site, kind="unknown")
    elif analysis:
        fs.add("Website analysis", f"not completed: {analysis.get('status')}", analysis.get("input_url") or "analyzer",
               kind="unknown")

    if home_html:
        text = BeautifulSoup(home_html, "html.parser").get_text(" ", strip=True)
        seen = set()
        for m in STAGE_CUES.finditer(text):
            cue = m.group(1).lower().replace("’", "'")
            if cue in seen:
                continue
            seen.add(cue)
            a, b = max(0, m.start() - 60), min(len(text), m.end() + 60)
            fs.add(f"Homepage says '{cue}'", text[a:b], company.get("homepage") or f"https://{company.get('domain')}/",
                   untrusted=True)

    if search is not None:
        add_search_mentions(fs, search, name, company.get("city") or "")
    return fs


def add_search_mentions(fs: FactSet, search, name: str, city: str, max_each: int = 3) -> None:
    """Job posts and press about this business, from two web searches. Listings and delivery apps are skipped:
    the analyzer already covers ordering. A result counts only if it names the business."""
    from ..gtm.domains import host
    own = (fs.subject.get("domain") or "").lower()
    jobs, news, seen = 0, 0, set()
    for q in (f'"{name}" {city} hiring', f'"{name}" {city}'):
        for r in search(q):
            dom = host(r["url"])
            if r["url"] in seen or not dom or dom == own or LISTING_SKIP.search(dom):
                continue
            seen.add(r["url"])
            if not mentions(f"{r['title']} {r['snippet']}", name):
                continue
            age = f" ({r['age'][:10]})" if r.get("age") else ""
            text = f"{r['title']}: {r['snippet']}{age}"
            if JOB_SITES.search(dom) and SEARCH_PAGE.search(r["url"]):
                continue                  # a job site's search results page, not a post by this business
            if (JOB_SITES.search(dom) or re.search(r"\b(hiring|job|jobs|careers?)\b", r["title"], re.I)) \
                    and jobs < max_each:
                fs.add("Job post", text, r["url"], kind="search", untrusted=True)
                jobs += 1
            elif NEWS_SITES.search(dom) and news < max_each:
                fs.add("Press mention", text, r["url"], kind="search", untrusted=True)
                news += 1
    if jobs == 0:
        fs.add("Job posts", "none found in web search", "web search", kind="not_found")
    if news == 0:
        fs.add("Press mentions", "none found in web search", "web search", kind="not_found")
