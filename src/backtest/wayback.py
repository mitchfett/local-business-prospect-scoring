"""Wayback Machine access: a site's distinct homepage captures, whether a capture is on Owner, and a session that lets
the unchanged live analyzer read a site as it was on a past date.

Recent captures are stored zstd-encoded; urllib3 decodes them only when backports.zstd is installed."""
from __future__ import annotations

import re
from datetime import datetime

from bs4 import BeautifulSoup

from ..collection.fingerprints import detect, load_fingerprints
from ..common.http import PoliteSession

CDX = "https://web.archive.org/cdx/search/cdx"
WB = re.compile(r"^https?://web\.archive\.org/web/(\d{14})[a-z_]*/(.+)$")
PROVIDERS = load_fingerprints()


def days(a: str, b: str) -> int:
    return (datetime.strptime(b[:8], "%Y%m%d") - datetime.strptime(a[:8], "%Y%m%d")).days


class Archive:
    def __init__(self, min_interval: float = 1.5):
        self.s = PoliteSession(min_interval=min_interval)
        self._snaps: dict = {}

    def captures(self, domain: str, frm: str | None = None, to: str | None = None) -> list[str]:
        """Timestamps of distinct (by content digest) 200 HTML homepage captures, oldest first."""
        params = {"url": domain + "/", "fl": "timestamp,mimetype", "filter": "statuscode:200", "collapse": "digest",
                  "output": "json"}
        if frm:
            params["from"] = frm
        if to:
            params["to"] = to
        r = self.s.get(CDX, params=params, timeout=90)
        r.raise_for_status()
        rows = r.json() if r.text.strip() else []
        return [x[0] for x in rows[1:] if "html" in x[1]]

    def snap(self, domain: str, ts: str) -> dict:
        """{'owner': bool, 'chars': visible text length} for the homepage capture at ts."""
        key = (domain, ts)
        if key not in self._snaps:
            try:
                r = self.s.get(f"https://web.archive.org/web/{ts}id_/http://{domain}/", timeout=90)
                html = r.text if r.status_code == 200 else ""
            except Exception:
                html = ""
            text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True) if html else ""
            self._snaps[key] = {"owner": "owner" in detect(html, PROVIDERS), "chars": len(text), "ok": bool(html)}
        return self._snaps[key]

    def switch(self, domain: str) -> dict:
        """Find the move to Owner: the last capture without Owner and the first with it, by binary search over
        distinct captures (assumes a site that moves to Owner stays on it). Unreadable captures are skipped."""
        ts = self.captures(domain)
        out: dict = {"captures": len(ts), "first_capture": ts[0][:8] if ts else None}
        if not ts:
            return {**out, "note": "never archived"}
        while ts and not self.snap(domain, ts[-1])["ok"]:
            ts.pop()
        if not ts or not self.snap(domain, ts[-1])["owner"]:
            return {**out, "note": "latest readable capture not on Owner"}
        if self.snap(domain, ts[0])["owner"]:
            return {**out, "first_owner": ts[0][:8], "note": "on Owner from first capture"}
        lo, hi = 0, len(ts) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self.snap(domain, ts[mid])["owner"]:
                hi = mid
            else:
                lo = mid
        return {**out, "last_pre_owner": ts[lo][:8], "first_owner": ts[hi][:8],
                "pre_chars": self.snap(domain, ts[lo])["chars"]}


class WaybackSession(PoliteSession):
    """Every request goes to the capture nearest `ts`. A capture taken on or after `cutoff` is refused (404), so
    nothing from after the switch leaks into the score. Responses carry the original URL, so the analyzer's
    same-site link logic works as it does on the live web."""

    def __init__(self, ts: str, cutoff: str | None = None):
        super().__init__(min_interval=1.5)
        self.ts, self.cutoff, self.used = ts, cutoff, []

    def request(self, method, url, *args, **kwargs):
        if "web.archive.org" not in url:
            url = f"https://web.archive.org/web/{self.ts}id_/{url}"
        kwargs["timeout"] = 90
        r = super().request(method, url, *args, **kwargs)
        m = WB.match(r.url)
        if m:
            cap, orig = m.groups()
            r.url = orig
            if self.cutoff and cap[:8] >= self.cutoff:
                r.status_code = 404
            else:
                self.used.append(cap[:8])
        if r.status_code == 200 and "content-type" not in r.headers:
            r.headers["content-type"] = "text/html"
        return r


def score_past(domain: str, ts: str, cutoff: str | None = None) -> dict:
    """The live analyzer and scoring model, run on the site as archived at ts."""
    from api.main import flatten
    from ..live.analyze import analyze
    from ..live.score import live_score
    s = WaybackSession(ts, cutoff)
    rep, _ = analyze(f"http://{domain}/", False, s)
    out = {"as_of": ts, "status": rep.status, "pages": len(rep.pages), "captures_used": sorted(set(s.used))}
    if rep.status == "ok":
        f = flatten(rep, live_score(rep))
        out.update({k: f.get(k) for k in ("fit_score", "tier", "confidence", "in_target_profile", "ordering_setup",
                                          "ordering_platform", "delivery_apps", "loyalty", "email_signup",
                                          "mobile_app")},
                   low_content=rep.low_content, owner=rep.signals["owner_customer"].value == "yes")
    return out
