"""Classify each site's ordering setup by following its 'Order' links (from saved pages).

For each collected site:
  1. find links whose text suggests ordering (order / delivery / pickup / takeout)
  2. follow each distinct external destination once (robots.txt respected) and fingerprint the landing page
  3. classify the ordering setup:
       direct_known_provider   - links to a recognised direct-ordering platform (Toast, Clover, Square, ...)
       direct_unidentified     - links to a branded or unknown ordering site whose platform is not identified
       marketplace_only        - only links to delivery marketplaces (DoorDash, Uber Eats, Skip, Fantuan)
       same_site_only          - order links stay on the restaurant's own site (embedded widget or menu page;
                                 needs review)
       none_found              - no order-type links found (NOT proof that ordering is unavailable)
Results are added to each site's summary.json under 'ordering'.

Usage: python -m src.collection.order_links
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from ..common.config import DATA_RAW
from ..common.http import PoliteSession
from .fingerprints import detect, load_fingerprints
from .websites import SiteCollector

ORDER_TEXT = re.compile(r"\border\b|\bdelivery\b|\bpick ?up\b|\btake-?out\b", re.I)
DIRECTORY_DOMAINS = ("bcrestaurants.ca",)   # listing sites, not ordering


def order_links(summary_path: Path, s: dict) -> tuple[set[str], set[str]]:
    site = urlparse(s["final_url"]).netloc.replace("www.", "")
    external, same = set(), set()
    for pg in s["pages"]:
        html = summary_path.with_name(f"page_{pg['i']}.html").read_text(encoding="utf-8")
        for a in BeautifulSoup(html, "html.parser").find_all("a", href=True):
            text = a.get_text(" ", strip=True)
            if not ORDER_TEXT.search(text) or len(text) > 60:
                continue
            u = urljoin(pg["url"], a["href"]).split("#")[0]
            d = urlparse(u).netloc.replace("www.", "")
            if not d or u.startswith(("mailto:", "tel:")):
                continue
            (same if d == site else external).add(u)
    return external, same


def classify(providers_found: dict, external_unidentified: list[str], same: set[str]) -> str:
    cats = {v["category"] for v in providers_found.values()}
    if "direct_ordering" in cats:
        return "direct_known_provider"
    if external_unidentified:
        return "direct_unidentified"
    if "delivery_marketplace" in cats:
        return "marketplace_only"
    if same:
        return "same_site_only"
    return "none_found"


def main() -> None:
    providers = load_fingerprints()
    col = SiteCollector(PoliteSession(min_interval=1.0), providers)
    tally: dict[str, int] = {}
    for sp in sorted((DATA_RAW / "websites").glob("*/summary.json")):
        s = json.loads(sp.read_text(encoding="utf-8"))
        if s.get("status") != "ok" or s.get("ordering"):   # already classified: don't re-fetch
            continue
        external, same = order_links(sp, s)
        found: dict[str, dict] = {}
        unidentified: list[str] = []
        seen_hosts: set[str] = set()
        for u in sorted(external):
            host = urlparse(u).netloc
            if host in seen_hosts or any(d in host for d in DIRECTORY_DOMAINS):
                continue
            seen_hosts.add(host)
            hit = detect(f'<a href="{u}"></a>', providers)          # the link itself
            landing = None
            if not hit:
                r, st = col.fetch(u)                                   # follow once, robots.txt respected
                if r is not None:
                    landing = r.url
                    hit = detect(r.text + f'<a href="{r.url}"></a>', providers)
            for name, info in hit.items():
                found.setdefault(name, {**info, "via": []})["via"].append(u)
            if not hit:
                unidentified.append(landing or u)
        s["ordering"] = {
            "setup": classify(found, unidentified, same),
            "providers": found,
            "unidentified_order_destinations": unidentified,
            "same_site_order_links": sorted(same)[:5],
        }
        # Merge into the site-level provider list too.
        for name, info in found.items():
            s["providers"].setdefault(name, {"category": info["category"], "status": info["status"], "pages": []})
        sp.write_text(json.dumps(s, indent=1), encoding="utf-8")
        tally[s["ordering"]["setup"]] = tally.get(s["ordering"]["setup"], 0) + 1
        print(f"  {s['member_id']:>3} {s['ordering']['setup']:<22} {sorted(found)} {unidentified[:2]}", flush=True)
    print("ordering setups:", tally)


if __name__ == "__main__":
    main()
