"""Collect restaurant-owned websites politely and extract rule-based signals.

For each sample member with a website candidate:
  * respects robots.txt for this project's user agent; skips social-media and marketplace URLs
  * fetches the homepage plus up to MAX_SUBPAGES same-site pages whose link text/URL suggests ordering, menu,
    locations, about, franchising, rewards, gift cards or catering
  * saves raw HTML to data/raw/websites/<member_id>/ (git-ignored, never published)
  * writes summary.json with detected providers (config/fingerprints.yaml) and keyword signals, each with the
    page URL where it was observed

Rule-based signals are first-pass evidence. They are verified or corrected in the extraction/verification step.

Usage: python -m src.collection.websites [--limit N] [--member ID]
       python -m src.collection.websites --redetect   (re-run fingerprints on saved pages; no network)
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.robotparser
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from ..common.config import DATA_RAW
from ..common.db import connect, now_iso
from ..common.http import USER_AGENT, PoliteSession
from .fingerprints import detect, load_fingerprints

MAX_SUBPAGES = 6
SKIP_DOMAINS = ("instagram.com", "facebook.com", "fb.com", "tiktok.com", "twitter.com", "x.com", "linktr.ee",
                "doordash.com", "ubereats.com", "skipthedishes.com", "fantuan.ca", "yelp.", "google.com",
                "tripadvisor.", "opentable.")
SUBPAGE_HINT = re.compile(r"order|menu|location|store|about|story|franchis|reward|loyal|gift|cater|contact|app",
                          re.I)
KEYWORDS = {
    "online_ordering_cue": re.compile(r"\border (?:online|now|pickup|delivery|ahead|here)\b|\bonline ordering\b", re.I),
    "loyalty_program": re.compile(r"\b(?:rewards? program|loyalty|earn points|points per|punch card|stamp card|"
                                  r"join (?:our )?rewards)\b", re.I),
    "email_signup": re.compile(r"\b(?:newsletter|subscribe|join (?:our )?(?:mailing|email) list|sign up for "
                               r"(?:our )?(?:emails?|news|offers))\b", re.I),
    "gift_cards": re.compile(r"\bgift ?cards?\b", re.I),
    "catering": re.compile(r"\bcatering\b", re.I),
    "franchising": re.compile(r"\bfranchis(?:e|ing) (?:opportunit|inquir|info)|\bown a franchise|\bbecome a franchisee",
                              re.I),
}
APP_LINK = re.compile(r"apps\.apple\.com|play\.google\.com/store", re.I)


def _excerpt(text: str, m: re.Match, width: int = 80) -> str:
    a, b = max(0, m.start() - width // 2), min(len(text), m.end() + width // 2)
    return " ".join(text[a:b].split())


class SiteCollector:
    def __init__(self, session: PoliteSession, providers: dict):
        self.s = session
        self.providers = providers
        self.robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def allowed(self, url: str) -> bool:
        host = urlparse(url).scheme + "://" + urlparse(url).netloc
        if host not in self.robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.s.get(host + "/robots.txt", timeout=15)
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
            except Exception:
                rp.parse([])
            self.robots[host] = rp
        return self.robots[host].can_fetch(USER_AGENT, url)

    def fetch(self, url: str):
        if not self.allowed(url):
            return None, "robots_disallowed"
        try:
            r = self.s.get(url, timeout=25)
        except Exception as e:
            return None, f"error:{type(e).__name__}"
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            return None, f"http_{r.status_code}"
        return r, "ok"

    def collect(self, member_id: int, start_url: str) -> dict:
        out_dir = DATA_RAW / "websites" / str(member_id)
        out_dir.mkdir(parents=True, exist_ok=True)
        summary = {"member_id": member_id, "start_url": start_url, "collected_at": now_iso(), "pages": [],
                   "providers": {}, "keywords": {}, "app_links": [], "status": None}
        if any(d in urlparse(start_url).netloc for d in SKIP_DOMAINS):
            summary["status"] = "skipped_social_or_marketplace"
            return self._save(out_dir, summary)
        home, status = self.fetch(start_url)
        if home is None:
            summary["status"] = status
            return self._save(out_dir, summary)
        summary["final_url"] = home.url
        site = urlparse(home.url).netloc.replace("www.", "")
        soup = BeautifulSoup(home.text, "html.parser")
        summary["title"] = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
        og = soup.find("meta", property="og:site_name")
        summary["og_site_name"] = og.get("content", "").strip() if og else ""
        summary["has_viewport_meta"] = bool(soup.find("meta", attrs={"name": "viewport"}))
        summary["https"] = home.url.startswith("https://")

        pages = [(home.url, home.text)]
        cands = []
        for a in soup.find_all("a", href=True):
            href = urljoin(home.url, a["href"]).split("#")[0]
            if urlparse(href).netloc.replace("www.", "") == site and href != home.url and \
                    SUBPAGE_HINT.search(href + " " + a.get_text(" ", strip=True)):
                cands.append(href)
        for href in list(dict.fromkeys(cands))[:MAX_SUBPAGES]:
            r, st = self.fetch(href)
            if r is not None:
                pages.append((r.url, r.text))
        for i, (url, html) in enumerate(pages):
            (out_dir / f"page_{i}.html").write_text(html, encoding="utf-8")
            text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
            summary["pages"].append({"i": i, "url": url, "text_chars": len(text)})
            for name, info in detect(html, self.providers).items():
                p = summary["providers"].setdefault(name, {**info, "pages": []})
                p["pages"].append(url)
            for k, rx in KEYWORDS.items():
                m = rx.search(text)
                if m and k not in summary["keywords"]:
                    summary["keywords"][k] = {"page": url, "excerpt": _excerpt(text, m)}
            summary["app_links"] += [u for u in re.findall(r'href="([^"]+)"', html) if APP_LINK.search(u)][:3]
        summary["app_links"] = sorted(set(summary["app_links"]))
        summary["low_content"] = summary["pages"][0]["text_chars"] < 400   # likely JavaScript-rendered
        summary["status"] = "ok"
        return self._save(out_dir, summary)

    @staticmethod
    def _save(out_dir, summary: dict) -> dict:
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
        return summary


def redetect() -> None:
    """Re-run provider fingerprints over saved pages after config/fingerprints.yaml changes.

    Additive: providers found by later steps (e.g. order_links following Order buttons) are kept.
    """
    providers = load_fingerprints()
    for sp in sorted((DATA_RAW / "websites").glob("*/summary.json")):
        s = json.loads(sp.read_text(encoding="utf-8"))
        added = []
        for pg in s.get("pages", []):
            html = sp.with_name(f"page_{pg['i']}.html").read_text(encoding="utf-8")
            for name, info in detect(html, providers).items():
                p = s["providers"].setdefault(name, {**info, "pages": []})
                if pg["url"] not in p.setdefault("pages", []):
                    p["pages"].append(pg["url"])
                    added.append(name)
                for u in info["matches"]:
                    if u not in p.setdefault("matches", []):
                        p["matches"].append(u)
        if added:
            sp.write_text(json.dumps(s, indent=1), encoding="utf-8")
            print(f"  {s['member_id']:>3} added: {sorted(set(added))}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--member", type=int)
    ap.add_argument("--redetect", action="store_true")
    args = ap.parse_args()
    if args.redetect:
        return redetect()
    conn = connect()
    q = ("SELECT s.member_id, json_extract(c.payload_json, '$.websiteUri') AS url FROM sample_members s "
         "JOIN google_cache c ON c.place_id = s.place_id AND c.tier = 'shortlist_enterprise' "
         "WHERE json_extract(c.payload_json, '$.websiteUri') IS NOT NULL")
    rows = conn.execute(q + (f" AND s.member_id = {int(args.member)}" if args.member else "")).fetchall()
    rows = [r for r in rows if args.member or not (DATA_RAW / "websites" / str(r["member_id"]) / "summary.json").exists()]
    col = SiteCollector(PoliteSession(min_interval=1.0), load_fingerprints())
    tally: dict[str, int] = {}
    for r in rows[: args.limit or None]:
        s = col.collect(r["member_id"], r["url"])
        tally[s["status"]] = tally.get(s["status"], 0) + 1
        print(f"  {r['member_id']:>3} {s['status']:<30} pages={len(s['pages'])} providers={sorted(s['providers'])}",
              flush=True)
    print("done:", tally)


if __name__ == "__main__":
    main()
