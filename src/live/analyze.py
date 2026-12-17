"""Analyze one restaurant website live, with the same rules as the Project 1 pipeline.

Nothing is written to disk: pages are fetched (robots.txt respected), checked in memory and discarded.

Every signal carries an evidence status:
  found      - observed; evidence gives the page and the matching link or text
  not_found  - looked for on the pages collected and not seen (NOT proof it is absent)
  unknown    - could not be checked (site blocked, script-only page, no result)

Usage: python -m src.live.analyze https://www.example.com [--pagespeed]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from ..collection.fingerprints import detect, load_fingerprints
from ..collection.order_links import DIRECTORY_DOMAINS, ORDER_TEXT, classify
from .contacts import business_email, contact_link
from ..collection.websites import APP_LINK, KEYWORDS, MAX_SUBPAGES, SKIP_DOMAINS, SUBPAGE_HINT, SiteCollector, _excerpt
from ..common.http import PoliteSession
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from ..extraction.seo import check_pages

PAGESPEED_API = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
MARKETPLACES = ("doordash", "ubereats", "skipthedishes", "fantuan")
NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                "eleven": 11, "twelve": 12}
LOCATIONS = re.compile(r"\b(\d{1,2}|" + "|".join(NUMBER_WORDS) + r")\s+(?:convenient\s+|great\s+)?"
                       r"(locations|stores|restaurants|branches)\b", re.I)


@dataclass
class Signal:
    key: str
    label: str
    value: str
    status: str                      # found | not_found | unknown
    evidence: list[dict] = field(default_factory=list)   # [{url, detail}]
    display: str = ""                # human-readable value, when value is a code


@dataclass
class Page:
    url: str
    html: str
    text: str


@dataclass
class Report:
    input_url: str
    status: str                      # ok | blocked | error | skipped_social_or_marketplace | ...
    final_url: str | None = None
    site_name: str | None = None
    pages: list[str] = field(default_factory=list)
    low_content: bool = False
    signals: dict[str, Signal] = field(default_factory=dict)
    seconds: float = 0.0

    def to_dict(self) -> dict:
        d = asdict(self)
        d["signals"] = {k: asdict(v) for k, v in self.signals.items()}
        return d


def normalise_url(url: str) -> str:
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    return url


def collect(col: SiteCollector, url: str) -> tuple[str, list[Page]]:
    """Homepage plus up to MAX_SUBPAGES same-site pages that look relevant. Returns (status, pages)."""
    if any(d in urlparse(url).netloc for d in SKIP_DOMAINS):
        return "skipped_social_or_marketplace", []
    home, status = col.fetch(url)
    if home is None:
        return status, []
    pages = [Page(home.url, home.text, BeautifulSoup(home.text, "html.parser").get_text(" ", strip=True))]
    site = urlparse(home.url).netloc.replace("www.", "")
    cands = []
    for a in BeautifulSoup(home.text, "html.parser").find_all("a", href=True):
        href = urljoin(home.url, a["href"]).split("#")[0]
        if urlparse(href).netloc.replace("www.", "") == site and href.rstrip("/") != home.url.rstrip("/") and \
                SUBPAGE_HINT.search(href + " " + a.get_text(" ", strip=True)):
            cands.append(href)
    for href in list(dict.fromkeys(cands))[:MAX_SUBPAGES]:
        r, _ = col.fetch(href)
        if r is not None:
            pages.append(Page(r.url, r.text, BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True)))
    return "ok", pages


def follow_order_links(col: SiteCollector, providers: dict, pages: list[Page]) -> dict:
    """Same logic as src/collection/order_links.py, on in-memory pages."""
    site = urlparse(pages[0].url).netloc.replace("www.", "")
    external, same = set(), set()
    for pg in pages:
        for a in BeautifulSoup(pg.html, "html.parser").find_all("a", href=True):
            text = a.get_text(" ", strip=True)
            if not ORDER_TEXT.search(text) or len(text) > 60:
                continue
            u = urljoin(pg.url, a["href"]).split("#")[0]
            d = urlparse(u).netloc.replace("www.", "")
            if not d or u.startswith(("mailto:", "tel:")):
                continue
            (same if d == site else external).add(u)
    found: dict[str, dict] = {}
    unidentified: list[str] = []
    seen: set[str] = set()
    for u in sorted(external):
        host = urlparse(u).netloc
        if host in seen or any(d in host for d in DIRECTORY_DOMAINS):
            continue
        seen.add(host)
        hit = detect(f'<a href="{u}"></a>', providers)
        landing = None
        if not hit:
            r, _ = col.fetch(u)
            if r is not None:
                landing = r.url
                hit = detect(r.text + f'<a href="{r.url}"></a>', providers)
        for name, info in hit.items():
            found.setdefault(name, {**info, "via": []})["via"].append(u)
        if not hit:
            unidentified.append(landing or u)
    return {"setup": classify(found, unidentified, same), "providers": found,
            "unidentified": unidentified, "same_site": sorted(same)[:5]}


def pagespeed(url: str, key: str | None) -> int | None:
    params = {"url": url, "strategy": "mobile", "category": "performance"}
    if key:
        params["key"] = key
    try:
        r = requests.get(PAGESPEED_API, params=params, timeout=90)
    except requests.RequestException:
        return None
    if r.status_code != 200:
        return None
    score = r.json().get("lighthouseResult", {}).get("categories", {}).get("performance", {}).get("score")
    return round(score * 100) if score is not None else None


def live_retry() -> Retry:
    """One quick retry. Retry-After is not honoured by waiting: urllib3 would sleep for as long as the server asks
    (one parked domain asked for minutes), outside our time budget. A 429 is returned as is, not retried."""
    return Retry(total=1, connect=1, read=0, backoff_factor=0.5, status_forcelist=(502, 503, 504),
                 allowed_methods=("GET",), respect_retry_after_header=False)


class LiveSession(PoliteSession):
    """For interactive use: short timeouts, one retry, and a total time budget. A site that hangs (some do for
    cloud-hosted requests) fails in seconds instead of minutes; pages after the budget are skipped."""

    def __init__(self, budget: float = 35.0, per_request: float = 8.0):
        super().__init__(min_interval=0.5)
        retry = live_retry()
        self.mount("https://", HTTPAdapter(max_retries=retry))
        self.mount("http://", HTTPAdapter(max_retries=retry))
        self.deadline = time.monotonic() + budget
        self.per_request = per_request

    def request(self, *args, **kwargs):
        left = self.deadline - time.monotonic()
        if left <= 1:
            raise TimeoutError("time budget used up")
        kwargs["timeout"] = min(kwargs.get("timeout") or self.per_request, self.per_request, left)
        kwargs["stream"] = True      # read the body ourselves, so a slow or endless response can't run past the limit
        r = super().request(*args, **kwargs)
        stop = time.monotonic() + min(self.per_request, left)
        body = bytearray()
        try:
            for chunk in r.iter_content(65536):
                body += chunk
                if len(body) > self.MAX_BYTES or time.monotonic() > stop:
                    break
        finally:
            r.close()
        r._content = bytes(body)
        return r

    MAX_BYTES = 3_000_000


def analyze(url: str, run_pagespeed: bool = False, session: PoliteSession | None = None) -> tuple[Report, list[Page]]:
    t0 = time.monotonic()
    url = normalise_url(url)
    providers = load_fingerprints()
    col = SiteCollector(session or LiveSession(), providers)
    status, pages = collect(col, url)
    rep = Report(input_url=url, status=status)
    if status != "ok":
        rep.seconds = round(time.monotonic() - t0, 1)
        return rep, pages

    home = BeautifulSoup(pages[0].html, "html.parser")
    og = home.find("meta", property="og:site_name")
    rep.final_url = pages[0].url
    rep.site_name = (og.get("content", "").strip() if og else "") or (home.title.get_text(strip=True) if home.title else "")
    rep.pages = [p.url for p in pages]
    rep.low_content = len(pages[0].text) < 400
    S = rep.signals

    # Providers fingerprinted from links / scripts on the restaurant's own pages.
    site_providers: dict[str, dict] = {}
    for pg in pages:
        for name, info in detect(pg.html, providers).items():
            site_providers.setdefault(name, {**info, "pages": []})["pages"].append(pg.url)

    # Ordering: follow Order buttons to identify the platform.
    o = follow_order_links(col, providers, pages)
    allp = {**site_providers, **o["providers"]}
    src_url = lambda v: (v.get("pages") or v.get("via") or [""])[0]
    direct = sorted(k for k, v in allp.items() if v["category"] == "direct_ordering")
    market = sorted(k for k, v in allp.items() if v["category"] == "delivery_marketplace")
    setup = {"direct_known_provider": "direct_online_ordering", "direct_unidentified": "direct_online_ordering",
             "marketplace_only": "marketplace_only", "none_found": "none_found",
             "same_site_only": "unclear"}[o["setup"]]
    if setup == "none_found" and direct:
        setup = "direct_online_ordering"        # an embedded ordering widget with no 'Order' text link
    ev = [{"url": src_url(v), "detail": f"{k}: {', '.join(v.get('matches', [])[:1])}"}
          for k, v in allp.items() if v["category"] in ("direct_ordering", "delivery_marketplace")]
    ev += [{"url": u, "detail": "Order link to an unidentified ordering site"} for u in o["unidentified"][:2]]
    label = {"direct_online_ordering": f"Direct online ordering ({', '.join(direct) or 'platform not identified'})",
             "marketplace_only": "Delivery apps only", "none_found": "No online ordering found",
             "unclear": "Order links stay on the site (platform unclear)"}[setup]
    S["ordering_setup"] = Signal("ordering_setup", "Online ordering", setup,
                                 "not_found" if setup == "none_found" else "unknown" if setup == "unclear" else "found", ev,
                                 display=label)
    S["ordering_platform"] = Signal("ordering_platform", "Ordering platform", ";".join(direct) or "",
                                    "found" if direct else "not_found")
    S["delivery_marketplace_links"] = Signal(
        "delivery_marketplace_links", "Delivery apps linked from site", ";".join(market) or "not_found",
        "found" if market else "not_found",
        [{"url": src_url(allp[m]), "detail": m} for m in market])

    # Keyword signals with a quoted excerpt.
    for key, label in (("loyalty_program", "Loyalty program"), ("email_signup", "Email / newsletter sign-up"),
                       ("gift_cards", "Gift cards"), ("catering", "Catering"), ("franchising", "Sells franchises")):
        hit = next(((pg, m) for pg in pages for m in [KEYWORDS[key].search(pg.text)] if m), None)
        S[key] = Signal(key, label, "present" if hit else "not_found", "found" if hit else "not_found",
                        [{"url": hit[0].url, "detail": _excerpt(hit[0].text, hit[1])}] if hit else [])
    apps = sorted({u for pg in pages for u in re.findall(r'href="([^"]+)"', pg.html) if APP_LINK.search(u)})
    S["branded_app"] = Signal("branded_app", "Branded mobile app", "present" if apps else "not_found",
                              "found" if apps else "not_found", [{"url": u, "detail": "app store link"} for u in apps[:2]])
    loc = None
    for pg in pages:
        for m in LOCATIONS.finditer(pg.text):
            k = m.group(1).lower()
            v = int(k) if k.isdigit() else NUMBER_WORDS[k]
            before = pg.text[max(0, m.start() - 25):m.start()].lower()
            if re.search(r"\b(top|best|of the|among|one of)\b", before):   # "top 5 restaurants in town"
                continue
            if 2 <= v <= 60 and (loc is None or v > loc[0]):
                loc = (v, pg, m)
    S["location_count"] = Signal("location_count", "Locations stated on site", str(loc[0]) if loc else "not_found",
                                 "found" if loc else "not_found",
                                 [{"url": loc[1].url, "detail": _excerpt(loc[1].text, loc[2])}] if loc else [])
    owner = "owner" in site_providers
    S["owner_customer"] = Signal("owner_customer", "Uses Owner already", "yes" if owner else "no",
                                 "found" if owner else "not_found",
                                 [{"url": site_providers["owner"]["pages"][0], "detail": "Owner assets"}] if owner else [])

    # The restaurant's own published business email (role inbox or own domain; never guessed).
    be = business_email(pages, pages[0].url, rep.site_name)
    if be is None and (cu := contact_link(pages)):       # one extra fetch, only when the email is still missing
        r, _ = col.fetch(cu)
        if r is not None:
            extra = Page(r.url, r.text, BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True))
            be = business_email([extra], pages[0].url, rep.site_name)
    S["business_email"] = Signal("business_email", "Published business email", be[0] if be else "not_found",
                                 "found" if be else "not_found",
                                 [{"url": be[1], "detail": "published on the restaurant's own site"}] if be else [])

    # Search basics.
    seo = check_pages(pages[0].url, [({"url": p.url, "text_chars": len(p.text)}, BeautifulSoup(p.html, "html.parser"))
                                     for p in pages])
    menu_label = {"html": "Readable text menu", "pdf": "PDF menu", "image_or_script": "Image or script-loaded menu",
                  "ordering_platform_only": "Menu only on the ordering platform", "unclear": "Menu format unclear",
                  "none_found": "No menu found"}[seo["menu_format"]]
    S["menu_format"] = Signal("menu_format", "Menu Google can read", menu_label,
                              "found" if seo["menu_format"] not in ("unclear", "none_found") else
                              "unknown" if seo["menu_format"] == "unclear" else "not_found")
    S["structured_data"] = Signal("structured_data", "Restaurant structured data (schema.org)",
                                  ", ".join(seo["food_schema"]) or "not_found",
                                  "found" if seo["has_food_schema"] else "not_found")
    S["meta_description"] = Signal("meta_description", "Homepage meta description",
                                   "present" if seo["meta_description"] else "not_found",
                                   "found" if seo["meta_description"] else "not_found")

    if run_pagespeed:
        ps = pagespeed(pages[0].url, os.environ.get("GOOGLE_MAPS_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
        S["pagespeed_mobile"] = Signal("pagespeed_mobile", "Mobile speed (PageSpeed, 0-100)",
                                       str(ps) if ps is not None else "unknown", "found" if ps is not None else "unknown")

    if rep.low_content:   # script-rendered homepage: absences are weak evidence
        for s in S.values():
            if s.status == "not_found":
                s.status = "unknown"
    rep.seconds = round(time.monotonic() - t0, 1)
    return rep, pages


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--pagespeed", action="store_true")
    args = ap.parse_args()
    rep, _ = analyze(args.url, run_pagespeed=args.pagespeed)
    print(json.dumps(rep.to_dict(), indent=1))


if __name__ == "__main__":
    main()
