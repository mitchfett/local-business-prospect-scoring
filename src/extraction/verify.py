"""Check every AI-extracted excerpt against the saved page text of the same site.

An excerpt that is not found verbatim (whitespace-normalised) in any collected page for that member is reported
and must be corrected before the finding is used. This is the guard against invented evidence.

Usage: python -m src.extraction.verify data/raw/extraction/ai_review_v1.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from bs4 import BeautifulSoup

from ..common.config import DATA_RAW


def norm(s: str) -> str:
    return " ".join((s or "").split()).casefold()


def site_text(member_id: str) -> str:
    d = DATA_RAW / "websites" / member_id
    parts = []
    for p in sorted(d.glob("page_*.html")):
        soup = BeautifulSoup(p.read_text(encoding="utf-8"), "html.parser")
        for t in soup(["script", "style", "noscript"]):
            t.decompose()
        parts.append(soup.get_text(" ", strip=True))
    return norm(" ".join(parts))


def excerpts(rec: dict):
    for field, val in rec.items():
        if isinstance(val, dict) and val.get("excerpt"):
            yield field, val["excerpt"]


def verify(path: Path) -> tuple[int, list[tuple[str, str, str]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    checked, failures = 0, []
    for mid, rec in data.items():
        if mid.startswith("_"):
            continue
        text = site_text(mid)
        for field, ex in excerpts(rec):
            checked += 1
            if norm(ex) not in text:
                failures.append((mid, field, ex))
    return checked, failures


def main() -> None:
    checked, failures = verify(Path(sys.argv[1]))
    print(f"{checked} excerpts checked, {len(failures)} not found verbatim")
    for f in failures:
        print("  NOT FOUND:", f)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
