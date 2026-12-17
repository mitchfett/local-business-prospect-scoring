"""Find a restaurant's own website from its licence, without Google.

Guess likely domains from the trade name, keep those that resolve, read the homepage (robots.txt respected) and
accept it only if the page shows the business name AND its city or street. When the homepage alone doesn't settle it
(a brand with several locations, a logo instead of a text name), its locations/contact/about pages are read too.
A looser name match (only the domain carries it, or the spelling differs from the licence) needs the licence's
exact street address on the page. A wrong match would attach another business's evidence to this licence, so
anything unconfirmed is left for a person instead of guessed.
"""
from __future__ import annotations

import re
import socket
import unicodedata
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .search import NOT_OWN_SITE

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


def flat_text(html: str) -> str:
    """Lower-case ASCII text of a page, plus what a logo-only page says in its meta tags and image alt text."""
    soup = BeautifulSoup(html, "html.parser")
    extra = [m.get("content") or "" for m in soup.find_all("meta")
             if (m.get("property") or m.get("name") or "").lower() in
             ("og:site_name", "og:title", "og:description", "description", "application-name")]
    extra += [i.get("alt") or "" for i in soup.find_all("img")]
    text = " ".join([soup.get_text(" ", strip=True), *extra]).lower()
    text = re.sub(r"['\u2018\u2019]", "", text)
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


DIRECTION = {"n": "north", "s": "south", "e": "east", "w": "west", "ne": "northeast", "nw": "northwest",
             "se": "southeast", "sw": "southwest"}


def address_on_page(flat: str, address: str | None) -> bool:
    """The licence's house number directly followed by its street name ('650 W 41ST AV' ~ '650 West 41st Avenue')."""
    m = re.match(r"\s*(?:(?:unit|suite)?\s*#?\w+\s*-\s*)?(\d+)\s+(.+)", (address or "").lower())
    if not m:
        return False
    words = re.findall(r"[a-z0-9]+", m.group(2))
    if len(words) > 1 and words[0] in DIRECTION:
        words = words[1:]
    if not words:
        return False
    street = re.sub(r"^(\d+)(st|nd|rd|th)$", r"\1(?:st|nd|rd|th)?", words[0])        # '10TH AV' ~ '10 Ave'
    dirs = "|".join([*DIRECTION, *DIRECTION.values()])
    return bool(re.search(rf"\b{m.group(1)}\W+(?:(?:{dirs})\W+)?{street}\b", flat))


def name_on_page(flat: str, name: str) -> bool:
    core = distinctive(name)[:2]
    return bool(core) and all(re.search(rf"\b{re.escape(w)}\b", flat) for w in core)


def page_matches(html: str, name: str, city: str, address: str | None) -> tuple[bool, str]:
    """Does this page belong to the licensed business? Returns (ok, reason)."""
    return text_matches(flat_text(html), name, city, address)


def text_matches(flat: str, name: str, city: str, address: str | None) -> tuple[bool, str]:
    if PARKED.search(flat[:3000]) and len(flat) < 3000:
        return False, "parked domain"
    if not name_on_page(flat, name):
        return False, "name not on page"
    if address_on_page(flat, address):
        return True, "name + address"
    street_words = set(ascii_words(address or "")) | {"st", "street", "ave", "avenue", "rd", "road", "dr", "drive"}
    if set(distinctive(name)) <= street_words:  # 'Homer St Cafe' at 898 Homer St: the name is mostly the street
        return False, "name is the street name, address not on page"
    if len(distinctive(name)) == 1:             # 'The News Cafe': "news" + "vancouver" is also any news site
        words = [w for w in ascii_words(name) if w not in ("the", "inc", "ltd", "limited", "corp")]
        if not re.search(r"\b" + r"\W+".join(map(re.escape, words)) + r"\b", flat):
            return False, "only one word of the name on page, no address"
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


INNER = re.compile(r"location|contact|find[-_ ]?us|visit|stores?\b|about|hours", re.I)
MAX_INNER = 3


def inner_links(html: str, base: str) -> list[str]:
    """Same-site pages likely to list addresses, locations pages first."""
    out = []
    for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        try:
            url = urljoin(base, a["href"]).split("#")[0]
            same = host(url) == host(base)
        except ValueError:
            continue
        if same and url.rstrip("/") != base.rstrip("/") and \
                INNER.search(urlsplit(url).path + " " + a.get_text(" ", strip=True)):
            out.append(url)
    return sorted(dict.fromkeys(out), key=lambda u: "location" not in u.lower())


def check_site(domain: str, name: str, city: str, address: str | None, fetch, results: list[str] = ()) -> dict:
    """Read a site's homepage and, when that doesn't settle it, up to MAX_INNER more pages: the ones the search
    returned, then its own locations/contact/about links. Returns {ok, why, url, html, exact}; exact = the
    licence's street address is on the site. ok with why 'address only...' means the name didn't match, so only
    the judge may accept it."""
    home, status = fetch(f"https://{domain}/")
    miss = {"ok": False, "why": status, "url": None, "html": "", "exact": False}
    flat, best = "", None
    if home is not None and NOT_OWN_SITE.search(host(home.url)):
        return {**miss, "why": f"redirects to {host(home.url)}"}       # e.g. a domain pointing at an Instagram page
    if home is not None:
        flat = flat_text(home.text)
        ok, why = text_matches(flat, name, city, address)
        miss["why"] = why
        if why == "parked domain":
            return miss
        best = {"ok": ok, "why": why, "url": home.url, "html": home.text, "exact": address_on_page(flat, address)}
        if ok and (best["exact"] or not results):
            return best
    named = home is not None and name_on_page(flat, name)
    in_domain = full_name_in_domain(domain, name)
    if not distinctive(name) or not (named or in_domain or results):
        return miss
    pages = [u for u in results if urlsplit(u).path.strip("/")]
    if home is not None and (named or in_domain):
        pages += inner_links(home.text, home.url)
    for url in list(dict.fromkeys(pages))[:MAX_INNER]:
        r, status = fetch(url)
        if r is None or (home is not None and host(r.url) != host(home.url) and host(r.url) != domain):
            continue
        inner = flat_text(r.text)
        exact = address_on_page(inner, address)
        ok, why = text_matches(inner + (" " + flat if named else ""), name, city, address)
        if not ok and exact:
            ok, why = True, ("name in domain + address" if in_domain else "address only, name differs")
        # the homepage is the better link to analyse, unless it belongs to a platform hosting many businesses
        own = home is not None and (named or in_domain or distinctive(name)[0] in domain_label(domain))
        if ok and (best is None or not best["ok"] or (exact and not best["exact"])):
            best = {"ok": True, "why": f"{why} on {urlsplit(r.url).path}", "url": home.url if own else r.url,
                    "html": r.text, "exact": exact}
        if best and best["exact"]:
            break
    if best and not best["ok"] and best["exact"]:
        best.update(ok=True, why="name in domain + address" if in_domain else "address only, name differs")
    return best if best and best["ok"] else miss


MAX_SEARCH_CANDIDATES = 5


def host(url: str) -> str:
    h = (urlsplit(url).hostname or "").lower()
    return h.removeprefix("www.")


def domain_label(domain: str) -> str:
    """The registered part only: 'lovelarte.some-directory.com' is the directory's site, not Lovelarte's."""
    parts = domain.split(".")
    return re.sub(r"[^a-z0-9]", "", parts[-2] if len(parts) > 1 else parts[0])


def name_in_domain(domain: str, name: str) -> bool:
    """Does the domain carry the name's leading distinctive word (makaam.ca for Makaam Modern Thai)? Only the
    first one counts: later words are often the cuisine ('thai'), which a food blog's domain can contain too."""
    core = distinctive(name)
    return bool(core) and len(core[0]) >= 4 and core[0] in domain_label(domain)


def full_name_in_domain(domain: str, name: str) -> bool:
    """Stricter: the first two distinctive words run together (all of them if there's one), ending included, so
    belli.pizza counts for Belli Pizza."""
    joined = "".join(distinctive(name)[:2])
    whole = domain_label(domain) + domain.rsplit(".", 1)[-1]
    return len(joined) >= 5 and joined in whole


def address_excerpt(html: str, address: str | None, width: int = 250) -> str:
    """The text around the licence's house number, so the judge sees it even far down a long locations page."""
    m = re.match(r"\D*(\d+)", address or "")
    text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    hits = [h.start() for h in re.finditer(rf"\b{m.group(1)}\b", text)] if m else []
    for i in hits:
        part = text[max(0, i - width):i + width]
        if address_on_page(part.lower(), address):
            return part
    return ""


def page_text(html: str, limit: int = 1500) -> str:
    return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)[:limit]


def find_website(name: str, city: str, address: str | None, fetch, search=None, judge=None) -> dict:
    """fetch(url) -> (response or None, status). Returns {url, reason, how, tried}; url is None when nothing matched.

    1. Guess domains from the name (free). 2. If none match and a search function is given, search the web for
    name + city, then name + street address, drop listing/social/news domains and check up to five sites with the
    same name-and-place test. A site whose domain carries the business name is accepted by rule when it is the only
    one passing, or the only one showing the licence's address. 3. Anything else that passes goes to the judge
    (if given), which must pick one with high confidence; otherwise the licence is left for a person."""
    tried, pages = [], {}

    def get(url):
        if url not in pages:
            pages[url] = fetch(url)
        return pages[url]

    for d in guesses(name, city):
        if not resolves(d):
            tried.append((d, "no DNS"))
            continue
        c = check_site(d, name, city, address, get)
        tried.append((d, c["why"]))
        if c["ok"] and not c["why"].startswith("address only"):
            return {"url": c["url"], "reason": c["why"], "how": "guess", "tried": tried}
    if search is None:
        return {"url": None, "reason": "no guess matched", "how": None, "tried": tried}

    place = CITY_LABEL.get(city, city.replace("_", " ")).title()
    queries = [f"{name} {place} BC"] + ([f"{name} {address} {place} BC"] if address else [])
    candidates, checked = [], set()

    def settled() -> dict | None:
        """The one candidate the rules can accept without the judge."""
        own = [c for c in candidates if name_in_domain(c["domain"], name) and "address only" not in c["why"]]
        exact = [c for c in own if c["exact"]]
        if len(exact) == 1:
            return exact[0]
        return own[0] if len(candidates) == 1 and own else None

    for q in queries:
        by_domain: dict[str, list[dict]] = {}
        for res in search(q):
            dom = host(res["url"])
            if dom and dom not in checked and not NOT_OWN_SITE.search(dom):   # listings aren't worth a line
                by_domain.setdefault(dom, []).append(res)
        for dom, results in by_domain.items():
            if len(checked) >= MAX_SEARCH_CANDIDATES:
                break
            checked.add(dom)
            c = check_site(dom, name, city, address, get, [r["url"] for r in results])
            tried.append((f"search:{dom}", c["why"]))
            if c["ok"]:
                candidates.append({**c, "domain": dom, "title": results[0]["title"], "snippet": results[0]["snippet"],
                                   "page_text": page_text(c["html"]),
                                   "address_excerpt": address_excerpt(c["html"], address)})
        c = settled()
        if c:
            return {"url": c["url"], "reason": f"search: {c['why']}", "how": "search", "tried": tried}
    if not candidates:
        return {"url": None, "reason": "no guess or search result matched", "how": None, "tried": tried}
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
