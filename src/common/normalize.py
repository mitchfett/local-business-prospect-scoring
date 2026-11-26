"""Name and address normalisation for duplicate matching.

Adapted from the matching rules in the earlier Cogsr licence scanner (dedupe.py), extended with
unit stripping and common street-type handling.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

_NAME_STOPWORDS = r"\b(restaurant|restaurants|cafe|café|inc|ltd|ltd\.|limited|corp|co|the|and|bistro|kitchen)\b"
_STREET_TYPES = {
    "street": "st", "st": "st", "avenue": "ave", "ave": "ave", "av": "ave", "road": "rd", "rd": "rd",
    "drive": "dr", "dr": "dr", "highway": "hwy", "hwy": "hwy", "way": "way", "boulevard": "blvd",
    "blvd": "blvd", "crescent": "cres", "cres": "cres", "court": "crt", "crt": "crt", "place": "pl",
    "pl": "pl", "lane": "ln", "ln": "ln", "parkway": "pkwy", "pkwy": "pkwy",
}


def norm_name(s: str | None) -> str:
    """Lower-case, drop bracketed text and filler words, keep only letters and digits."""
    s = (s or "").lower()
    s = re.sub(r"\(.*?\)", "", s)
    s = s.replace("&", " and ")
    s = re.sub(_NAME_STOPWORDS, " ", s)
    return re.sub(r"[^a-z0-9]", "", s)


def norm_address(s: str | None) -> str:
    """Return 'number street-name street-type' (e.g. '1234 kingsway ave'), or '' if no civic number.

    Unit prefixes like '101-1234' or '#101 1234' are removed.
    """
    s = (s or "").lower().replace(",", " ")
    s = re.sub(r"#\s*\w+\s+", "", s)                  # '#101 1234 Main'
    s = re.sub(r"\b\w+\s*-\s*(\d{2,6})\b", r"\1", s)  # '101-1234 Main' -> '1234 Main'
    m = re.search(r"\b(\d{2,6})\s+([a-z0-9 ]+)", s)
    if not m:
        return ""
    number, rest = m.group(1), m.group(2).split()
    words = []
    for w in rest:
        if w in _STREET_TYPES:
            words.append(_STREET_TYPES[w])
            break
        if w in {"vancouver", "burnaby", "surrey", "richmond", "bc", "british", "columbia"}:
            break
        words.append(w)
    return f"{number} {' '.join(words)}".strip()


def to_iso_date(value) -> str | None:
    """Convert ArcGIS epoch-milliseconds, epoch seconds, or 'YYYY-MM-DD...' strings to an ISO date."""
    if value in (None, "", 0):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1e11 else value
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    s = str(value).strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})(\d{6})?", s)  # '20261008' or '20260827000000'
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date().isoformat()
        except ValueError:
            return None
    for fmt in ("%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt).date().isoformat()
        except ValueError:
            pass
    return None


def join_address(*parts) -> str:
    """Join address fragments, skipping blanks; a unit is written as 'unit-number'."""
    clean = [str(p).strip() for p in parts if p not in (None, "") and str(p).strip()]
    return " ".join(clean)
