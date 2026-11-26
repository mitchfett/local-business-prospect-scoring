"""Detect technology providers in a website's HTML using config/fingerprints.yaml."""
from __future__ import annotations

import re

from ..common.config import load_yaml

_URL_ATTR = re.compile(r"""(?:href|src|data-src|action)\s*=\s*["']([^"']+)["']""", re.I)


def load_fingerprints() -> dict:
    return load_yaml("fingerprints")["providers"]


def detect(html: str, providers: dict | None = None) -> dict[str, dict]:
    """Return {provider: {category, status, matches: [urls]}} for providers found in link/script/image URLs.

    Only URL attributes are searched (not visible text), so a page that merely mentions 'DoorDash'
    in a sentence does not count as a DoorDash link.
    """
    providers = providers or load_fingerprints()
    urls = [u.lower() for u in _URL_ATTR.findall(html or "")]
    found: dict[str, dict] = {}
    for name, spec in providers.items():
        hits = sorted({u for u in urls for p in spec["patterns"] if p.lower() in u})
        if hits:
            found[name] = {"category": spec["category"], "status": spec["status"], "matches": hits[:5]}
    return found


def is_owner_customer(html: str, providers: dict | None = None) -> bool:
    return "owner" in detect(html, providers)
