"""Build a compact, reviewable text digest of each collected site for AI-assisted extraction.

The digest keeps only lines relevant to the signals being extracted (ordering, delivery, locations,
loyalty, email capture, franchising, app), plus third-party script/iframe domains that may reveal embedded
ordering widgets. Digests are local working files (data/raw/digests/, git-ignored).

Usage: python -m src.extraction.digest
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from ..common.config import DATA_RAW

RELEVANT = re.compile(r"order|deliver|pick ?up|take-?out|location|franchis|reward|loyal|points|newsletter|subscribe|"
                      r"\bapp\b|download|catering|gift card|sign up|join", re.I)
COMMON_SCRIPT_HOSTS = ("google", "gstatic", "facebook", "fbcdn", "jquery", "cloudflare", "jsdelivr", "unpkg",
                       "squarespace", "wix", "wp.com", "wordpress", "shopify", "typekit", "fonts.", "youtube",
                       "vimeo", "instagram", "twitter", "doubleclick", "hotjar", "cookie", "recaptcha", "bootstrap")
MAX_CHARS = 2200


def page_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script", "style", "noscript", "svg"]):
        t.decompose()
    return soup.get_text("\n", strip=True)


def build(member_dir) -> str | None:
    sp = member_dir / "summary.json"
    s = json.loads(sp.read_text(encoding="utf-8"))
    if s.get("status") != "ok":
        return None
    lines_out, ext_hosts = [], set()
    for pg in s["pages"]:
        html = (member_dir / f"page_{pg['i']}.html").read_text(encoding="utf-8")
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup.find_all(["script", "iframe"], src=True):
            h = urlparse(tag["src"]).netloc.lower()
            if h and not any(c in h for c in COMMON_SCRIPT_HOSTS):
                ext_hosts.add(h)
        keep = [ln for ln in page_text(html).split("\n") if RELEVANT.search(ln) and 3 < len(ln) < 220]
        if keep:
            lines_out.append(f"[page {pg['i']}] {pg['url']}")
            lines_out += [f"  {ln}" for ln in dict.fromkeys(keep)]
    body = "\n".join(lines_out)[:MAX_CHARS]
    o = s.get("ordering", {})
    head = [
        f"member {s['member_id']} | {s.get('og_site_name') or s.get('title', '')}",
        f"url: {s['final_url']} | low_content={s.get('low_content')} | viewport={s.get('has_viewport_meta')}",
        f"rule ordering setup: {o.get('setup')} | providers: {sorted(s['providers'])}",
        f"unidentified order destinations: {o.get('unidentified_order_destinations', [])}",
        f"same-site order links: {o.get('same_site_order_links', [])}",
        f"third-party script/iframe hosts: {sorted(ext_hosts)[:12]}",
        f"app links: {s.get('app_links', [])[:2]}",
    ]
    return "\n".join(head) + "\n---\n" + body


def main() -> None:
    out = DATA_RAW / "digests"
    out.mkdir(parents=True, exist_ok=True)
    n = 0
    for d in sorted((DATA_RAW / "websites").iterdir(), key=lambda p: int(p.name)):
        text = build(d)
        if text:
            (out / f"{d.name}.txt").write_text(text, encoding="utf-8")
            n += 1
    print(f"{n} digests -> {out}")


if __name__ == "__main__":
    main()
