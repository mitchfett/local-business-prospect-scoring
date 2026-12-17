"""Find each tracked shop's website and published email, and save the consent proof with it.

    python -m src.outreach.finder --segment "Coffee / cafe"
    python -m src.outreach.finder --segment "Hair salon" "Nail salon" --sample 100

Resumable: shops already done are skipped, errors are retried on the next run. The sample is drawn with a fixed seed
from every shop in the segments, so re-running finishes the same sample. Nothing is sent to anyone.
"""
from __future__ import annotations

import argparse
import random
import re
import sys
import threading
from concurrent.futures import CancelledError, ThreadPoolExecutor, as_completed

from bs4 import BeautifulSoup
from dotenv import load_dotenv

from ..common.config import ROOT
from ..common.db import now_iso
from .tracker import connect

SEED = 20261217
# A statement that the business doesn't want unsolicited messages. CASL's published-address basis fails with one.
_WHAT = r"(?:unsolicited|solicitations?|solicitors?|soliciting|sales (?:e-?mails?|calls?|pitch(?:es)?|inquir\w+)|" \
        r"marketing (?:e-?mails?|messages?|solicitations?)|commercial (?:e-?mails?|electronic messages?)|spam)"
NO_SOLICIT = re.compile(
    rf"\b(?:no|do not (?:send|accept|want)|don.?t (?:send|accept|want)|not accept(?:ing)?|not be (?:accepted|"
    rf"answered)|please refrain from)\b[^.!?]{{0,40}}\b{_WHAT}\b|\bunsolicited\b[^.!?]{{0,60}}\bnot\b", re.I)
FIELDS = ("website", "website_how", "loyalty", "ordering", "email", "email_url", "email_seen_at", "no_solicit_notice",
          "finder_status", "finder_at")


def has_notice(texts: list[str]) -> bool:
    return any(NO_SOLICIT.search(" ".join(t.split())) for t in texts)


class Locked:
    """One search at a time across workers: the search client paces itself but isn't thread-safe."""

    def __init__(self, search):
        self.search, self.lock = search, threading.Lock()

    def __call__(self, q):
        with self.lock:
            return self.search(q)


def look_up(shop: dict, search, judge) -> dict:
    from api.main import GuardedSession
    from ..gtm.domains import find_website
    from ..gtm.pipeline import new_fetch
    from ..live.analyze import analyze, normalise_url
    out = dict.fromkeys(FIELDS)
    out["finder_at"] = now_iso()
    site = find_website(shop["name"], shop["city"], shop["address"], new_fetch(), search, judge)
    if not site["url"]:
        return {**out, "finder_status": "no_website"}
    out.update(website=site["url"], website_how=site["how"])
    rep, pages = analyze(normalise_url(site["url"]), False, GuardedSession())
    out["finder_status"] = f"site_{rep.status}"
    if rep.status != "ok":
        return out
    signal = rep.signals
    out["loyalty"] = signal["loyalty_program"].status if "loyalty_program" in signal else None
    out["ordering"] = signal["ordering_setup"].value if "ordering_setup" in signal else None
    mail = signal["business_email"]
    if mail.status == "found":
        texts, url = [p.text for p in pages], mail.evidence[0]["url"]
        checked = True
        if url not in [p.url for p in pages]:            # found on a contact page read separately
            r, _ = new_fetch()(url)
            checked = r is not None
            if checked:
                texts.append(BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True))
        # None = the page couldn't be checked, which keeps the shop off the sendable list
        notice = 1 if has_notice(texts) else 0 if checked else None
        out.update(email=mail.value, email_url=url, email_seen_at=now_iso(), no_solicit_notice=notice)
    return out


def pick(conn, segments: list[str], sample: int | None) -> list[dict]:
    marks = ",".join("?" * len(segments))
    rows = [dict(r) for r in conn.execute(
        f"SELECT * FROM shops WHERE segment IN ({marks}) ORDER BY city, licence", segments)]
    if sample and sample < len(rows):
        rows = random.Random(SEED).sample(rows, sample)
    return [r for r in rows if not r["finder_status"] or r["finder_status"] == "error"]


def save(conn, code: str, found: dict) -> None:
    conn.execute(f"UPDATE shops SET {', '.join(f'{k}=:{k}' for k in FIELDS)} WHERE code=:code",
                 {**{k: found.get(k) for k in FIELDS}, "code": code})
    conn.commit()


def main(argv=None) -> int:
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser()
    ap.add_argument("--segment", nargs="+", required=True)
    ap.add_argument("--sample", type=int)
    ap.add_argument("--limit", type=int, help="stop after this many shops")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args(argv)
    from ..gtm.pipeline import finders
    search, judge = finders(True, True)
    if not search or not judge:
        raise SystemExit("needs BRAVE_API_KEY and ANTHROPIC_API_KEY in .env")
    conn = connect()
    todo = pick(conn, a.segment, a.sample)[:a.limit]
    print(f"{len(todo)} shops to look up", flush=True)
    locked, errors = Locked(search), 0
    with ThreadPoolExecutor(a.workers) as ex:
        jobs = {ex.submit(look_up, s, locked, judge): s for s in todo}
        for i, job in enumerate(as_completed(jobs), 1):
            shop = jobs[job]
            try:
                found = job.result()
            except CancelledError:
                continue
            except Exception as e:
                errors += 1
                if search.out_of_credit:                 # stop: guess-only results would look like the full method
                    ex.shutdown(wait=False, cancel_futures=True)
                found = {"finder_status": "error", "finder_at": now_iso()}
                print(f"  {shop['name'][:40]}: {type(e).__name__} {str(e)[:120]}", flush=True)
            save(conn, shop["code"], found)
            if i % 25 == 0:
                print(f"  {i}/{len(todo)} done", flush=True)
    print(f"done, {errors} errors; searches {search.calls}, Claude calls {judge.calls}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
