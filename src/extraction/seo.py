"""Restaurant-specific SEO checks on the saved website pages (offline, no network).

These are the things that decide whether Google can understand a restaurant site, beyond Lighthouse's generic
checklist:
  - structured data: schema.org Restaurant / FoodEstablishment / LocalBusiness JSON-LD (hours, address, menu)
  - menu format: an HTML text menu Google can read, versus a PDF or image-only menu, or no menu found
  - homepage title and meta description present, and a non-generic title
  - an <h1> on the homepage

Descriptive only: NOT an input to the scoring model (which was fixed before scoring). Only up to 7 pages per site
were saved, so "not found" means not found on those pages.

Usage: python -m src.extraction.seo          -> writes data/raw/websites/<member>/seo_checks.json
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from ..common.config import DATA_RAW

FOOD_TYPES = {"restaurant", "foodestablishment", "cafeorcoffeeshop", "bakery", "barorpub", "fastfoodrestaurant",
              "icecreamshop", "localbusiness"}
GENERIC_TITLE = re.compile(r"^\s*(home|homepage|welcome|index|untitled|my site|website)\s*$", re.I)
IMAGE_EXT = re.compile(r"\.(jpe?g|png|webp|gif)(\?|$)", re.I)
MENU_WORD = re.compile(r"\bmenus?\b", re.I)
PRICE = re.compile(r"\$\s?\d{1,3}(?:\.\d{2})?|\b\d{1,3}\.\d{2}\b")
RICH_MENU_CHARS = 2500


def _types(node) -> set[str]:
    """All @type values in a JSON-LD blob, lower-cased, walking @graph and nested objects."""
    out: set[str] = set()
    if isinstance(node, list):
        for n in node:
            out |= _types(n)
    elif isinstance(node, dict):
        t = node.get("@type")
        for v in (t if isinstance(t, list) else [t]):
            if isinstance(v, str):
                out.add(v.lower())
        for v in node.values():
            if isinstance(v, (dict, list)):
                out |= _types(v)
    return out


def check_site(folder) -> dict | None:
    s = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    if s.get("status") != "ok":
        return None
    pages = []
    for p in s.get("pages", []):
        f = folder / f"page_{p['i']}.html"
        if f.exists():
            pages.append((p, BeautifulSoup(f.read_text(encoding="utf-8", errors="replace"), "html.parser")))
    if not pages:
        return None
    return {"member_id": s["member_id"], **check_pages(s.get("final_url", ""), pages)}


def check_pages(final_url: str, pages: list) -> dict:
    """Core checks. pages: [(info, soup)] where info has 'url' and 'text_chars'; the homepage comes first."""
    home = pages[0][1]

    schema_types: set[str] = set()
    for _, soup in pages:
        for tag in soup.find_all("script", type="application/ld+json"):
            try:
                schema_types |= _types(json.loads(tag.string or ""))
            except (json.JSONDecodeError, TypeError):
                continue
    food_schema = sorted(schema_types & FOOD_TYPES)

    # Menu format. "html" = a readable text menu: a saved menu page (or the homepage) carrying at least 5 prices,
    # or a saved menu page with substantial text. A saved menu page that is thin is probably an image or a
    # script-loaded widget, which Google reads poorly.
    site_host = urlparse(final_url).hostname or ""
    menu_pages = [(p, soup) for p, soup in pages
                  if MENU_WORD.search(p["url"]) or MENU_WORD.search(soup.title.get_text() if soup.title else "")]
    html_menu = (any(len(PRICE.findall(soup.get_text(" "))) >= 5 for _, soup in menu_pages + pages[:1])
                 or any((p.get("text_chars") or 0) >= RICH_MENU_CHARS for p, _ in menu_pages))
    menu_links = [urljoin(p["url"], a.get("href", "")) for p, soup in pages for a in soup.find_all("a", href=True)
                  if MENU_WORD.search(a.get("href", "") + " " + a.get_text(" ", strip=True))]
    pdf_menu = any(".pdf" in h.lower() for h in menu_links)
    image_menu = any(IMAGE_EXT.search(h) for h in menu_links)
    external_only = bool(menu_links) and all((urlparse(h).hostname or "") not in ("", site_host) for h in menu_links)
    if html_menu:
        menu_format = "html"
    elif pdf_menu:
        menu_format = "pdf"
    elif image_menu or menu_pages:
        menu_format = "image_or_script"
    elif external_only:
        menu_format = "ordering_platform_only"
    elif menu_links:
        menu_format = "unclear"
    else:
        menu_format = "none_found"

    title = (home.title.get_text(strip=True) if home.title else "") or ""
    desc = home.find("meta", attrs={"name": re.compile("^description$", re.I)})
    return {
        "host": urlparse(final_url).hostname,
        "pages_checked": len(pages),
        "food_schema": food_schema,
        "has_food_schema": bool(food_schema),
        "menu_format": menu_format,
        "title_present": bool(title),
        "title_generic": bool(GENERIC_TITLE.match(title)) if title else None,
        "meta_description": bool(desc and (desc.get("content") or "").strip()),
        "h1_present": home.find("h1") is not None,
    }


def main() -> None:
    n = 0
    for folder in sorted((DATA_RAW / "websites").iterdir()):
        if not (folder / "summary.json").exists():
            continue
        r = check_site(folder)
        if r is None:
            continue
        (folder / "seo_checks.json").write_text(json.dumps(r, indent=1), encoding="utf-8")
        n += 1
    print(f"SEO checks written for {n} sites")


if __name__ == "__main__":
    main()
