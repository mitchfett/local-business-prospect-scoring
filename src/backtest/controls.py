"""Matched comparison group: for each scored Owner customer, up to K nearby independent restaurants that did not
move to Owner, each scored as its site was archived around the customer's pre-Owner date.

Candidates come from OpenStreetMap: restaurants, cafes and fast-food places within RADIUS_M of the customer that
list a website and carry no chain brand tag. Like the customers, a control must have an archived website, and the
capture used is the one nearest the customer's date (within WINDOW_DAYS). A candidate on Owner at that date, or on
Owner today, is a customer, not a control, and is left out.

    python -m src.backtest.controls --k 3
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests

from ..collection.fingerprints import detect
from ..common.http import PoliteSession
from ..gtm.search import NOT_OWN_SITE
from .customers import CUSTOMERS, OUT, load, save
from .history import HISTORY
from .wayback import PROVIDERS, Archive, days, score_past

CONTROLS = OUT / "controls.json"
OVERPASS = "https://overpass-api.de/api/interpreter"
RADIUS_M = 5000
WINDOW_DAYS = 120


def nearby(lat: str, lon: str, s: requests.Session) -> list[dict]:
    q = (f'[out:json][timeout:60];nwr["amenity"~"^(restaurant|fast_food|cafe)$"]["website"]'
         f'["brand:wikidata"!~"."](around:{RADIUS_M},{lat},{lon});out tags;')
    for attempt in range(3):
        r = s.post(OVERPASS, data={"data": q}, timeout=120)
        if r.status_code == 200:
            break
        time.sleep(20 * (attempt + 1))
    else:
        r.raise_for_status()
    out = []
    for e in r.json().get("elements", []):
        t = e.get("tags", {})
        host = urlparse(t["website"] if "//" in t["website"] else "http://" + t["website"]).netloc.lower()
        host = host.removeprefix("www.")
        if host and not NOT_OWN_SITE.search(host) and "owner.com" not in host:
            out.append({"osm": f'{e["type"]}/{e["id"]}', "name": t.get("name"), "domain": host})
    return out


def live_owner(host: str, web: PoliteSession) -> bool:
    try:
        r = web.get(f"https://{host}/", timeout=15)
        return "owner" in detect(r.text, PROVIDERS)
    except Exception:
        return False


CANDIDATE_SECONDS = 180    # wall-clock cap per candidate: a trickling archived page can stall a request forever
_pool = ThreadPoolExecutor(max_workers=4)


def check(arc: Archive, web: PoliteSession, domain: str, at: str) -> dict | None:
    """Score one candidate as archived nearest `at`, or None if it can't be a control."""
    caps = arc.captures(domain, frm=str(int(at[:4]) - 1), to=str(int(at[:4]) + 1))
    caps = [t for t in caps if abs(days(t, at)) <= WINDOW_DAYS]
    if not caps:
        return None
    ts = min(caps, key=lambda t: abs(days(t, at)))
    if arc.snap(domain, ts)["owner"] or live_owner(domain, web):
        return None
    sc = score_past(domain, ts)
    if sc.get("status") != "ok" or sc.get("owner"):
        return None
    return sc


def run(k: int, seed: int = 11, retry_empty: bool = False) -> dict:
    cust, hist, ctrl = load(CUSTOMERS), load(HISTORY), load(CONTROLS)
    customer_domains = {c["domain"] for c in cust.values() if c.get("domain")}
    used = {c["domain"] for v in ctrl.values() for c in v.get("controls", [])}
    arc, osm, web = Archive(), requests.Session(), PoliteSession(min_interval=0.5)
    osm.headers["User-Agent"] = web.headers["User-Agent"]
    todo = [key for key, h in hist.items() if (h.get("pre_score") or {}).get("status") == "ok"
            and cust[key].get("lat")
            and (key not in ctrl or (retry_empty and not ctrl[key]["controls"]))]
    for n, key in enumerate(todo, 1):
        c, h = cust[key], hist[key]
        at = h["last_pre_owner"]
        try:
            cands = [x for x in nearby(c["lat"], c["lon"], osm) if x["domain"] not in customer_domains | used]
        except Exception as e:
            print(f"  overpass {c['domain']}: {type(e).__name__}", flush=True)
            continue
        random.Random(f"{seed}:{key}").shuffle(cands)
        got, tried = [], 0
        for x in cands:
            if len(got) >= k or tried >= 4 * k:
                break
            tried += 1
            try:
                sc = _pool.submit(check, arc, web, x["domain"], at).result(timeout=CANDIDATE_SECONDS)
            except Exception as e:
                print(f"    {x['domain']}: {type(e).__name__}", flush=True)
                continue
            if sc is None:
                continue
            got.append({**x, "score": sc})
            used.add(x["domain"])
        ctrl[key] = {"customer": c["domain"], "city": c.get("city"), "at": at, "candidates": len(cands),
                     "controls": got}
        print(f'{n:4}/{len(todo)} {c["domain"]:32} {c.get("city") or "":16} cands={len(cands):3} '
              f'controls={[g["score"]["fit_score"] for g in got]}', flush=True)
        save(CONTROLS, ctrl)
    return ctrl


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="python -m src.backtest.controls", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--retry-empty", action="store_true", help="retry customers saved with no controls")
    a = ap.parse_args()
    run(a.k, retry_empty=a.retry_empty)
    import os
    os._exit(0)    # don't wait on abandoned worker threads
