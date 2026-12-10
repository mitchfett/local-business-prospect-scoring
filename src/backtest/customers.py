"""Owner.com customers: discover them, then find and verify each one's own website.

discover: Owner builds each customer's branded app and publishes it under the restaurant's own name with a bundle
id starting com.owner. Apple's public search API is queried with common cuisine words and only com.owner.* apps
are kept. (Customers with a branded app are a subset of all Owner customers; the write-up says so.)

find: the app's Support link on its App Store page (the restaurant's own site for Owner-built apps), plus an
optional paid web search; the first candidate whose live homepage loads Owner's assets is the restaurant's site. The Owner fingerprint is the verification, so no judge is needed. City and coordinates come from
the site's schema.org data, for matching comparison restaurants later.

    python -m src.backtest.customers discover
    python -m src.backtest.customers find --sample 400 [--search]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from urllib.parse import urlparse

import requests

from ..collection.fingerprints import detect
from ..common.config import ROOT
from ..common.http import PoliteSession
from ..gtm.search import BRAVE, NOT_OWN_SITE
from .wayback import PROVIDERS

OUT = ROOT / "data" / "backtest"
APPS = OUT / "owner_apps.json"
CUSTOMERS = OUT / "customers.json"
TERMS = ["pizza", "pizzeria", "grill", "taco", "tacos", "sushi", "cafe", "kitchen", "burger", "thai", "indian",
         "mexican", "bbq", "wings", "deli", "bakery", "kabob", "mediterranean", "greek", "italian", "ramen", "pho",
         "noodle", "curry", "halal", "vegan", "burrito", "bagel", "diner", "seafood", "poke", "vietnamese",
         "restaurant", "bistro", "cantina", "shawarma", "gyro", "chicken", "steak", "salad", "bowl", "boba",
         "dumpling", "falafel", "biryani", "wok", "smokehouse", "sandwich", "subs", "eatery"]
JSONLD = {k: re.compile(rf'"{k}"\s*:\s*"?([^",}}]+)') for k in ("addressLocality", "addressRegion", "addressCountry",
                                                                 "latitude", "longitude")}


def load(path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save(path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


def discover() -> dict:
    apps = load(APPS)
    s = requests.Session()
    for t in TERMS:
        r = s.get("https://itunes.apple.com/search", params={"term": t, "entity": "software", "country": "us",
                                                            "limit": 200}, timeout=30)
        if r.status_code != 200:
            print(f"{t}: HTTP {r.status_code}; waiting")
            time.sleep(30)
            continue
        new = 0
        for a in r.json().get("results", []):
            if a.get("bundleId", "").startswith("com.owner.") and str(a["trackId"]) not in apps:
                apps[str(a["trackId"])] = {"name": a["trackName"], "seller": a.get("sellerName"),
                                           "seller_url": a.get("sellerUrl"), "app_released": a.get("releaseDate", "")[:10],
                                           "bundle": a["bundleId"]}
                new += 1
        print(f"{t:14} +{new:4}  total {len(apps)}", flush=True)
        time.sleep(3.5)                        # Apple allows about 20 searches a minute
    save(APPS, apps)
    return apps


def place(html: str) -> dict:
    p = {k: (m.group(1).strip() if (m := rx.search(html)) else None) for k, rx in JSONLD.items()}
    return {"city": p["addressLocality"], "region": p["addressRegion"], "country": p["addressCountry"],
            "lat": p["latitude"], "lon": p["longitude"]}


def verify(host: str, web: PoliteSession) -> dict | None:
    try:
        r = web.get(f"https://{host}/", timeout=15)
    except Exception:
        return None
    if r.status_code != 200 or "owner" not in detect(r.text, PROVIDERS):
        return None
    return {"domain": urlparse(r.url).netloc.lower().removeprefix("www."), **place(r.text)}


SUPPORT = re.compile(r'"text":"Support".{0,400}?"url":"(https?://[^"]+)"')


def support_url(app_id: str, s: requests.Session) -> str | None:
    """The app's Support link on its App Store page: for Owner-built apps, the restaurant's own site."""
    r = s.get(f"https://apps.apple.com/us/app/id{app_id}", timeout=30)
    m = SUPPORT.search(r.text) if r.status_code == 200 else None
    return m.group(1) if m else None


def search_hosts(name: str, s: requests.Session) -> list[str]:
    """Paid fallback (Brave, about $5 per 1,000 searches); only with --search."""
    r = s.get(BRAVE, params={"q": f"{name} restaurant", "count": 8, "country": "US"}, timeout=20,
              headers={"X-Subscription-Token": os.environ["BRAVE_API_KEY"], "Accept": "application/json"})
    time.sleep(1.1)
    r.raise_for_status()
    return [urlparse(x["url"]).netloc.lower().removeprefix("www.") for x in (r.json().get("web") or {}).get("results") or []]


def find(sample: int, seed: int = 7, search: bool = False) -> dict:
    apps, cust = load(APPS), load(CUSTOMERS)
    ids = sorted(apps)
    random.Random(seed).shuffle(ids)           # fixed random sample: re-runs extend it, never reshuffle
    todo = [i for i in ids[:sample] if i not in cust or (not cust[i].get("domain") and not cust[i].get("support_checked"))]
    bs, web = requests.Session(), PoliteSession(min_interval=0.5)
    apple = PoliteSession(min_interval=1.0)
    searches = 0
    for n, i in enumerate(todo, 1):
        a = apps[i]
        cands = [u for u in (a.get("seller_url"), support_url(i, apple)) if u]
        if search:
            cands += search_hosts(a["name"], bs)
            searches += 1
        hosts = []
        for u in cands:
            h = urlparse(u if "//" in u else "http://" + u).netloc.lower().removeprefix("www.")
            if h and not NOT_OWN_SITE.search(h) and "owner.com" not in h and "ordersave" not in h and h not in hosts:
                hosts.append(h)
        found = None
        for h in hosts[:4]:
            if found := verify(h, web):
                break
        cust[i] = {**a, "app_id": i, "source": "app_store", **(found or {"domain": None}), "tried": hosts[:4],
                   "support_checked": True}
        print(f'{n:4}/{len(todo)} {a["name"][:36]:37} {(found or {}).get("domain") or "-":32} '
              f'{(found or {}).get("city") or ""}', flush=True)
        if n % 20 == 0:
            save(CUSTOMERS, cust)
    save(CUSTOMERS, cust)
    ok = sum(1 for c in cust.values() if c.get("domain"))
    print(f"{ok} of {len(cust)} verified; {searches} searches this run")
    return cust


def main(argv=None) -> int:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    ap = argparse.ArgumentParser(prog="python -m src.backtest.customers", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["discover", "find"])
    ap.add_argument("--sample", type=int, default=400)
    ap.add_argument("--search", action="store_true", help="also try a paid web search (Brave) per restaurant")
    a = ap.parse_args(argv)
    discover() if a.command == "discover" else find(a.sample, search=a.search)
    return 0


if __name__ == "__main__":
    sys.exit(main())
