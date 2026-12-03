"""Find a restaurant's own website from its licence, without Google.

Guess likely domains from the trade name, keep those that resolve, read the homepage (robots.txt respected) and
accept it only if the page shows the business name AND its city or street. A wrong match would attach another
business's evidence to this licence, so anything unconfirmed is left for a person instead of guessed.
"""
from __future__ import annotations

import re
import socket
import unicodedata

from bs4 import BeautifulSoup

GENERIC = {"the", "and", "restaurant", "restaurants", "cafe", "café", "kitchen", "bar", "grill", "eatery", "bistro",
           "house", "inc", "ltd", "limited", "corp", "co", "company", "bc", "canada", "food", "foods", "express",
           "holdings", "enterprises", "group", "of", "a", "on", "at", "by", "n"}
CITY_LABEL = {"vancouver": "vancouver", "coquitlam": "coquitlam", "new_westminster": "new westminster",
              "port_moody": "port moody", "maple_ridge": "maple ridge", "burnaby": "burnaby", "surrey": "surrey",
              "langley_township": "langley", "delta": "delta"}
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


def find_website(name: str, city: str, address: str | None, fetch) -> dict:
    """fetch(url) -> (response or None, status). Returns {url, reason, tried}; url is None when nothing matched."""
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
            return {"url": r.url, "reason": why, "tried": tried}
    return {"url": None, "reason": "no guess matched", "tried": tried}
