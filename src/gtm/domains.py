"""Find a restaurant's own website from its licence, without Google.

Guess likely domains from the trade name, keep those that resolve, read the homepage (robots.txt respected) and
accept it only if the page shows the business name AND its city or street. A wrong match would attach another
business's evidence to this licence, so anything unconfirmed is left for a person instead of guessed.
"""
from __future__ import annotations

import re
import socket
import unicodedata
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

GENERIC = {"the", "and", "restaurant", "restaurants", "cafe", "café", "kitchen", "bar", "grill", "eatery", "bistro",
           "house", "inc", "ltd", "limited", "corp", "co", "company", "bc", "canada", "food", "foods", "express",
           "holdings", "enterprises", "group", "of", "a", "on", "at", "by", "n"}
CITY_LABEL = {"vancouver": "vancouver", "coquitlam": "coquitlam", "new_westminster": "new westminster",
              "port_moody": "port moody", "maple_ridge": "maple ridge", "burnaby": "burnaby", "surrey": "surrey",
              "langley_township": "langley", "delta": "delta", "calgary": "calgary", "edmonton": "edmonton",
              "toronto": "toronto"}
PARKED = re.compile(r"domain (is )?for sale|buy this domain|parked (free|domain)|this domain may be for sale|"
                    r"godaddy|sedo|hugedomains|future home of", re.I)
TLDS = (".ca", ".com")
MAX_GUESSES = 10


def ascii_words(name: str) -> list[str]:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower().replace("&", " and ")
    s = re.sub(r"['’]", "", s)
    return re.findall(r"[a-z0-9]+", s)


def distinctive(name: str) -> list[str]:
    """Words that identify the business (not 'restaurant', 'cafe', 'ltd'...)."""
    return [w for w in ascii_words(name) if w not in GENERIC and len(w) > 1]


def guesses(name: str, city: str) -> list[str]:
    """Candidate domains, most likely first: full name, distinctive words, first word, first two words,
    name + city, then hyphenated forms. .ca before .com (Metro Vancouver)."""
    full, core = ascii_words(name), distinctive(name)
    if not core:
        return []
    place = re.sub(r"[^a-z]", "", CITY_LABEL.get(city, ""))
    stems = ["".join(full), "".join(core), core[0], "".join(core[:2]),
             "".join(core) + place if place else "", "-".join(full), "-".join(core)]
    seen, out = set(), []
    for stem in stems:
        if len(stem) < 4:          # 'abc.ca' style guesses match unrelated businesses too often
            continue
        for tld in TLDS:
            d = stem + tld
            if d not in seen:
                seen.add(d)
                out.append(d)
    return out[:MAX_GUESSES]


def resolves(domain: str) -> bool:
    try:
        socket.getaddrinfo(domain, 443, proto=socket.IPPROTO_TCP)
        return True
    except (socket.gaierror, UnicodeError):
        return False


def page_matches(html: str, name: str, city: str, address: str | None) -> tuple[bool, str]:
    """Does this page belong to the licensed business? Returns (ok, reason)."""
    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True).lower()
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    flat = re.sub(r"['’]", "", text)
    if PARKED.search(flat[:3000]) and len(flat) < 3000:
        return False, "parked domain"
    core = distinctive(name)[:2]
    if not core or not all(re.search(rf"\b{re.escape(w)}\b", flat) for w in core):
        return False, "name not on page"
    place = CITY_LABEL.get(city, city.replace("_", " "))
    street = None
    if address:
        m = re.search(r"\d+\s+(?:[NSEW]\s+)?([A-Za-z]{3,})", address)
        street = m.group(1).lower() if m else None
    if place in flat:
        return True, f"name + city ({place})"
    if street and re.search(rf"\b{re.escape(street)}\b", flat):
        return True, f"name + street ({street})"
    return False, "name found but not city or street"


MAX_SEARCH_CANDIDATES = 5


def host(url: str) -> str:
    h = (urlsplit(url).hostname or "").lower()
    return h.removeprefix("www.")


def name_in_domain(domain: str, name: str) -> bool:
    """Does the domain carry the name's leading distinctive word (makaam.ca for Makaam Modern Thai)? Only the
    first one counts: later words are often the cuisine ('thai'), which a food blog's domain can contain too."""
    stem = re.sub(r"[^a-z0-9]", "", domain.rsplit(".", 1)[0])
    core = distinctive(name)
    return bool(core) and len(core[0]) >= 4 and core[0] in stem


def page_text(html: str, limit: int = 1500) -> str:
    return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)[:limit]


def find_website(name: str, city: str, address: str | None, fetch, search=None, judge=None) -> dict:
    """fetch(url) -> (response or None, status). Returns {url, reason, how, tried}; url is None when nothing matched.

    1. Guess domains from the name (free). 2. If none match and a search function is given, search the web, drop
    listing/social/news domains and check up to five results with the same name-and-place test. One passing result
    whose domain carries the business name is accepted by rule. 3. Anything else that passes goes to the judge
    (if given), which must pick one with high confidence; otherwise the licence is left for a person."""
    tried = []
    for d in guesses(name, city):
        if not resolves(d):
            tried.append((d, "no DNS"))
            continue
        url = f"https://{d}/"
        r, status = fetch(url)
        if r is None:
            tried.append((d, status))
            continue
        ok, why = page_matches(r.text, name, city, address)
        tried.append((d, why))
        if ok:
            return {"url": r.url, "reason": why, "how": "guess", "tried": tried}
    if search is None:
        return {"url": None, "reason": "no guess matched", "how": None, "tried": tried}

    from .search import NOT_OWN_SITE
    place = CITY_LABEL.get(city, city.replace("_", " ")).title()
    seen = {d.split("/")[0] for d, _ in tried}
    candidates = []
    for res in search(f"{name} {place} BC"):
        dom = host(res["url"])
        if not dom or dom in seen:
            continue
        seen.add(dom)
        if NOT_OWN_SITE.search(dom):
            continue                      # listings and social sites aren't worth a line in the record
        if sum(t[0].startswith("search:") for t in tried) >= MAX_SEARCH_CANDIDATES:
            break
        hit = None
        for url in dict.fromkeys([f"https://{dom}/", res["url"]]):      # homepage first, then the result page
            r, status = fetch(url)
            if r is None:
                why = status
                continue
            ok, why = page_matches(r.text, name, city, address)
            if ok:
                hit = r
                break
        tried.append((f"search:{dom}", why))
        if hit is not None:
            candidates.append({"domain": dom, "url": hit.url, "why": why, "title": res["title"],
                               "snippet": res["snippet"], "page_text": page_text(hit.text)})
    if not candidates:
        return {"url": None, "reason": "no guess or search result matched", "how": None, "tried": tried}
    if len(candidates) == 1 and name_in_domain(candidates[0]["domain"], name):
        c = candidates[0]
        return {"url": c["url"], "reason": f"search: {c['why']}", "how": "search", "tried": tried}
    if judge is None:
        return {"url": None, "reason": f"{len(candidates)} search result(s) need a person to choose", "how": None,
                "tried": tried}
    verdict = judge(name, place, address, candidates)
    tried.append(("claude", f"{verdict['domain'] or 'none'} ({verdict['confidence']}): {verdict['reason'][:200]}"))
    if verdict["domain"] and verdict["confidence"] == "high":
        c = next(c for c in candidates if c["domain"] == verdict["domain"])
        return {"url": c["url"], "reason": f"search + Claude: {verdict['reason'][:200]}", "how": "search+claude",
                "tried": tried}
    return {"url": None, "reason": "Claude was not confident in any search result", "how": None, "tried": tried}
