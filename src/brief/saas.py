"""SaaS pack collector: website + public job board (Greenhouse, Lever, Ashby) + news search.

The job board is the strongest free signal: which teams are hiring, how fast, and which tools the job
descriptions name. Boards are found from links on the company's own careers page; a guessed board name is used
only when the board's own data names the company, so another company's jobs are never attached.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .facts import FactSet, mentions

BOARD_LINK = re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([a-z0-9_-]+)|"
                        r"jobs\.lever\.co/([a-z0-9_.-]+)|jobs\.ashbyhq\.com/([a-z0-9_.%-]+)", re.I)
TOKEN = re.compile(r"^[a-z0-9_.-]{2,60}$", re.I)
CAREERS_PATHS = ["careers", "jobs", "company/careers", "about/careers", "join-us"]
MARKETING_SCRIPTS = {"HubSpot": "js.hs-scripts.com|js.hsforms.net|hs-analytics", "Marketo": "munchkin|mktoForms",
                     "Pardot": "pi.pardot.com", "Salesforce (web-to-lead)": "webto.salesforce.com",
                     "Segment": "cdn.segment.com", "Intercom": "widget.intercom.io", "Drift": "js.driftt.com",
                     "6sense": "j.6sc.co", "Clearbit": "tag.clearbitscripts.com", "Chili Piper": "chilipiper",
                     "Google Tag Manager": "googletagmanager.com", "Hotjar": "static.hotjar.com",
                     "Zendesk": "static.zdassets.com", "Qualified": "js.qualified.com"}
GTM_ROLE = re.compile(r"\b(sales|account executive|sdr|bdr|business development|revenue|revops|rev ops|"
                      r"go[- ]to[- ]market|gtm|marketing|growth|customer success|sales ?ops|partnerships)\b", re.I)
REVOPS_ROLE = re.compile(r"\b(rev ?ops|revenue operations|sales operations|sales ops|gtm (?:ops|operations|engineer)|"
                        r"go[- ]to[- ]market (?:operations|engineer)|marketing operations|crm|salesforce (?:admin|"
                        r"administrator|developer))\b", re.I)
NEWS_QUERY = '"{name}" (funding OR raises OR "Series" OR launches OR acquires OR expansion OR layoffs)'


def name_from_title(title: str, domain: str) -> str:
    """'Agentic Infrastructure - Vercel' -> 'Vercel': the title part that carries the domain's name, else the domain."""
    stem = re.sub(r"[^a-z0-9]", "", domain.split(".")[0].lower())
    parts = [p.strip() for p in re.split(r"\s[|\-–—:·]\s", title) if p.strip()]
    for part in sorted(parts, key=len):
        if stem and stem in re.sub(r"[^a-z0-9]", "", part.lower()):
            return part
    return domain.split(".")[0].capitalize()


def text_of(html: str) -> str:
    return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)


def board_from_html(html: str) -> tuple[str, str] | None:
    m = BOARD_LINK.search(html or "")
    if not m:
        return None
    for ats, tok in zip(("greenhouse", "lever", "ashby"), m.groups()):
        if tok and TOKEN.match(tok):
            return ats, tok
    return None


# ---- job boards (public, documented, no key) --------------------------------------------------------------------
def fetch_board(ats: str, token: str, http=None) -> dict | None:
    """-> {company, jobs: [{title, team, location, posted, url, text}]} or None if the board doesn't exist."""
    http = http or requests
    try:
        if ats == "greenhouse":
            meta = http.get(f"https://boards-api.greenhouse.io/v1/boards/{token}", timeout=15)
            if meta.status_code != 200:
                return None
            r = http.get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs", params={"content": "true"},
                         timeout=20)
            r.raise_for_status()
            jobs = [{"title": j["title"], "team": ((j.get("departments") or [{}])[0] or {}).get("name"),
                     "location": (j.get("location") or {}).get("name"),
                     "posted": j.get("first_published") or j.get("updated_at"), "url": j.get("absolute_url"),
                     "text": text_of(unescape(j.get("content") or ""))} for j in r.json().get("jobs", [])]
            return {"company": meta.json().get("name"), "jobs": jobs}
        if ats == "lever":
            r = http.get(f"https://api.lever.co/v0/postings/{token}", params={"mode": "json"}, timeout=20)
            if r.status_code != 200:
                return None
            jobs = [{"title": j["text"], "team": (j.get("categories") or {}).get("team"),
                     "location": (j.get("categories") or {}).get("location"),
                     "posted": ms_to_iso(j.get("createdAt")), "url": j.get("hostedUrl"),
                     "text": j.get("descriptionPlain") or ""} for j in r.json()]
            return {"company": None, "jobs": jobs}
        if ats == "ashby":
            r = http.get(f"https://api.ashbyhq.com/posting-api/job-board/{token}", timeout=20)
            if r.status_code != 200:
                return None
            jobs = [{"title": j["title"], "team": j.get("department") or j.get("team"), "location": j.get("location"),
                     "posted": j.get("publishedAt"), "url": j.get("jobUrl"), "text": j.get("descriptionPlain") or ""}
                    for j in r.json().get("jobs", []) if j.get("isListed", True)]
            return {"company": None, "jobs": jobs}
    except (requests.RequestException, ValueError, KeyError):
        return None
    return None


def unescape(s: str) -> str:
    import html
    return html.unescape(s)


def ms_to_iso(ms) -> str | None:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat() if ms else None


def board_is_theirs(board: dict, name: str, domain: str) -> bool:
    """For a guessed board: the board's company name, or its job text, must name the company or its domain."""
    if board.get("company") and mentions(board["company"], name):
        return True
    sample = " ".join(j["text"][:3000] for j in board["jobs"][:5])
    return bool(sample) and (domain.lower() in sample.lower() or mentions(sample, name))


def find_board(name: str, domain: str, pages: dict[str, str], http=None) -> tuple[str, str, dict, str] | None:
    """-> (ats, token, board, how) from links on the site's pages, else a verified guess from the domain."""
    for url, html in pages.items():
        hit = board_from_html(html)
        if hit:
            board = fetch_board(*hit, http=http)
            if board is not None:
                return hit[0], hit[1], board, f"linked from {url}"
    stem = domain.split(".")[0]
    for ats in ("greenhouse", "ashby", "lever"):
        board = fetch_board(ats, stem, http=http)
        if board and board["jobs"] and board_is_theirs(board, name, domain):
            return ats, stem, board, "board name guessed from the domain and checked against the board's content"
    return None


def board_facts(fs: FactSet, ats: str, token: str, board: dict, how: str, tools: list[str],
                now: datetime | None = None) -> None:
    now = now or datetime.now(timezone.utc)
    jobs = board["jobs"]
    src = {"greenhouse": f"https://boards.greenhouse.io/{token}", "lever": f"https://jobs.lever.co/{token}",
           "ashby": f"https://jobs.ashbyhq.com/{token}"}[ats]
    fs.add("Public job board", f"{ats} ({how})", src)
    fs.add("Open roles", len(jobs), src)
    if not jobs:
        return
    teams = Counter((j["team"] or "unspecified") for j in jobs)
    fs.add("Open roles by team", ", ".join(f"{t} {n}" for t, n in teams.most_common(20)), src)
    locs = Counter((j["location"] or "unspecified") for j in jobs)
    fs.add("Open roles by location", ", ".join(f"{l} {n}" for l, n in locs.most_common(5)), src)
    recent = [j for j in jobs if (d := parse_date(j["posted"])) and d >= now - timedelta(days=30)]
    fs.add("Roles posted in the last 30 days", len(recent), src, volatile=True)
    gtm = [j for j in jobs if GTM_ROLE.search(j["title"])]
    if gtm:
        fs.add("Go-to-market roles open", "; ".join(j["title"] for j in gtm[:20]) + (f" (+{len(gtm) - 20} more)"
               if len(gtm) > 20 else ""), src)
    else:
        fs.add("Go-to-market roles open", "none among the open roles", src, kind="not_found")
    ops = [j["title"] for j in jobs if REVOPS_ROLE.search(j["title"])]
    fs.add("Revenue or sales operations roles open", "; ".join(ops[:10]) or "none among the open roles", src,
           kind="observed" if ops else "not_found")
    newest = sorted((j for j in jobs if j["posted"]), key=lambda j: j["posted"], reverse=True)[:5]
    for j in newest:
        fs.add("Recently posted role", f"{j['title']} ({j['team'] or 'team not given'}; {j['posted'][:10]})",
               j["url"] or src, volatile=True)
    named = Counter()
    for j in jobs:
        for t in tools:
            if re.search(rf"(?<![\w-]){re.escape(t)}(?![\w-])", j["text"]):
                named[t] += 1
    if named:
        fs.add("Tools named in job descriptions", ", ".join(f"{t} ({n} posts)" for t, n in named.most_common(12)),
               src)


def parse_date(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ---- the collector ----------------------------------------------------------------------------------------------
def collect(domain: str, name: str | None, fetch, tools: list[str], search=None, http=None) -> FactSet:
    """fetch(url) -> (response or None, status): the guarded, robots-respecting site fetcher."""
    home_url = f"https://{domain}/"
    pages: dict[str, str] = {}
    r, status = fetch(home_url)
    fs = FactSet({"domain": domain, "name": name})
    if r is None:
        fs.add("Website", f"homepage could not be read ({status})", home_url, kind="unknown")
    else:
        pages[r.url] = r.text
        soup = BeautifulSoup(r.text, "html.parser")
        title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
        name = name or name_from_title(title, domain)
        fs.subject["name"] = name
        meta = soup.find("meta", attrs={"name": "description"})
        fs.add("Homepage title", title, r.url, untrusted=True)
        fs.add("Homepage description", meta.get("content") if meta else None, r.url, untrusted=True)
        h1 = soup.find("h1")
        fs.add("Homepage headline", h1.get_text(" ", strip=True) if h1 else None, r.url, untrusted=True)
        found = [tool for tool, pat in MARKETING_SCRIPTS.items() if re.search(pat, r.text, re.I)]
        fs.add("Marketing and sales tools loaded on the website", ", ".join(found) or None, r.url)
        pr, _ = fetch(urljoin(r.url, "/pricing"))
        fs.add("Pricing page", "public pricing page found" if pr is not None else "no public /pricing page",
               urljoin(r.url, "/pricing"), kind="observed" if pr is not None else "not_found")
        links = [a.get("href") for a in soup.find_all("a", href=True)
                 if re.search(r"career|jobs|join", a.get("href") + a.get_text(), re.I)]
        for href in list(dict.fromkeys(links))[:2] + [f"/{p}" for p in CAREERS_PATHS]:
            if board_from_html(" ".join(pages.values())):
                break
            url = urljoin(r.url, href)
            if url in pages or not url.startswith(("http://", "https://")):
                continue
            cr, _ = fetch(url)
            if cr is not None:
                pages[cr.url] = cr.text
    name = fs.subject["name"] or domain
    hit = find_board(name, domain, pages, http=http)
    if hit:
        board_facts(fs, *hit, tools=tools)
    else:
        fs.add("Public job board", "none found (Greenhouse, Lever, Ashby checked)", home_url, kind="not_found")
    if search is not None:
        n = 0
        for res in search(NEWS_QUERY.format(name=name)):
            if n >= 5 or not mentions(f"{res['title']} {res['snippet']}", name):
                continue
            age = f" ({res['age'][:10]})" if res.get("age") else ""
            fs.add("News or announcement", f"{res['title']}: {res['snippet']}{age}", res["url"], kind="search",
                   untrusted=True)
            n += 1
        if n == 0:
            fs.add("News", "nothing found in web search", "web search", kind="not_found")
    return fs
