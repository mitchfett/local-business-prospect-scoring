"""The restaurant's own published business email, read from the pages the analyzer already fetched.

Rules (kept narrow on purpose):
- Only addresses the restaurant publishes on its own site: mailto: links and plain-text addresses.
- Role inboxes (info@, hello@, catering@ ...) and any address on the restaurant's own domain qualify.
- A free-mail address (gmail.com ...) qualifies only when it is a role inbox or carries the business's name,
  so a staff member's personal address listed on the site is not picked up.
- Platform and template addresses (website builders, ordering platforms, example.com) are ignored.
No guessing of addresses, no pattern-built firstname@ emails, no third-party enrichment.
"""
from __future__ import annotations

import html as htmllib
import re
from urllib.parse import unquote, urlparse

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,24}")
ROLE = re.compile(r"^(info|hello|hi|contact|contactus|enquiries|inquiries|general|admin|office|team|events?|"
                  r"catering|orders?|ordering|reservations?|bookings?|book|eat|dine|food|kitchen|manager|management|"
                  r"owners?|careers|jobs|hiring|media|press|marketing|sales|feedback|support|mail|restaurant)\b", re.I)
FREE_MAIL = {"gmail.com", "googlemail.com", "hotmail.com", "hotmail.ca", "outlook.com", "live.com", "live.ca",
             "yahoo.com", "yahoo.ca", "icloud.com", "me.com", "shaw.ca", "telus.net", "rogers.com", "protonmail.com",
             "proton.me", "aol.com", "msn.com", "sympatico.ca", "bell.net"}
IGNORE_DOMAINS = ("example.", "sentry", "wixpress.com", "wix.com", "squarespace.com", "godaddy.com", "domain.com",
                  "email.com", "yourdomain", "website.com", "toasttab.com", "squareup.com", "clover.com",
                  "doordash.com", "ubereats.com", "skipthedishes.com", "shopify.com", "mailchimp.com", "sentry.io",
                  "cloudflare.com", "wordpress.com", "w3.org", "schema.org", "google.com")
IMAGE_TAIL = re.compile(r"\.(png|jpe?g|gif|webp|svg|avif)$", re.I)
CAREER_ROLE = re.compile(r"^(careers|jobs|hiring)\b", re.I)


def _site(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def _brand_tokens(site: str, name: str | None) -> set[str]:
    words = re.findall(r"[a-z0-9]{4,}", f"{site.split('.')[0]} {name or ''}".lower())
    return {w for w in words if w not in {"restaurant", "kitchen", "cafe", "grill", "house", "the", "and", "bar"}}


def candidates(pages: list, site_url: str) -> list[tuple[str, str]]:
    """(address, page url) pairs in page order, from mailto: links first, then visible text."""
    out, seen = [], set()
    for pg in pages:
        raw = htmllib.unescape(pg.html)
        found = [unquote(m).split("?")[0] for m in re.findall(r'mailto:([^"\'>\s]+)', raw, re.I)]
        found += EMAIL.findall(pg.text or "")
        for e in found:
            e = e.strip().strip(".,;:").lower()
            if EMAIL.fullmatch(e) and e not in seen:
                seen.add(e)
                out.append((e, pg.url))
    return out


def rank(address: str, site: str, brand: set[str]) -> int | None:
    """Lower is better; None = not a usable business address."""
    local, _, domain = address.partition("@")
    if IMAGE_TAIL.search(address) or any(d in domain for d in IGNORE_DOMAINS) or len(local) > 40:
        return None
    own = domain == site or domain.endswith("." + site) or site.endswith("." + domain)
    role = bool(ROLE.match(local))
    if own:
        return 0 if role and not CAREER_ROLE.match(local) else 1 if not role else 3
    if domain in FREE_MAIL:
        branded = any(t in local for t in brand)
        if branded or role:
            return 2
        return None                      # a person's own free-mail address
    if role and not CAREER_ROLE.match(local) and any(t in domain.split(".")[0] for t in brand):
        return 2                         # the same business on a sister domain, e.g. a restaurant group's domain
    return None                          # another company's domain (agency, platform, landlord)


def contact_link(pages: list) -> str | None:
    """An unread same-site contact page linked from the pages we have, if any."""
    from bs4 import BeautifulSoup
    from urllib.parse import urljoin
    if not pages:
        return None
    site, read = _site(pages[0].url), {p.url.rstrip("/") for p in pages}
    for a in BeautifulSoup(pages[0].html, "html.parser").find_all("a", href=True):
        u = urljoin(pages[0].url, a["href"]).split("#")[0]
        if _site(u) == site and u.rstrip("/") not in read and                 re.search(r"contact", u + " " + a.get_text(" ", strip=True), re.I):
            return u
    return None


def business_email(pages: list, site_url: str, name: str | None = None) -> tuple[str, str] | None:
    """Best published business address and the page it was found on, or None."""
    site = _site(site_url)
    brand = _brand_tokens(site, name)
    scored = [(r, i, e, u) for i, (e, u) in enumerate(candidates(pages, site_url))
              if (r := rank(e, site, brand)) is not None]
    if not scored:
        return None
    _, _, e, u = min(scored)
    return e, u
