"""Email coverage test: how many local shops can we reach, and at what cost, by method?

Same 100 shops for every method, so the methods are compared on equal footing:
  * ours   - licence name + address -> website finder (domain guess, Brave search, Claude judge) -> the analyzer
             reads the site and keeps only an email the shop publishes itself (src/live/contacts.py)
  * apollo - Apollo organisation/people lookup on the same shops (filled in afterwards, apollo_* columns)
  * clay   - Clay work-email waterfall on the same shops (filled in afterwards from Clay's export, clay_* columns)

Sample: 100 shops drawn at random (fixed seed) from independent core-tier shops in
data/processed/local_shops_vancouver.csv, trade-named businesses only (a licence without a trade name can be a
person's own name). Run `python -m src.market.local_shops` first.

    python -m src.market.email_test sample          # draw the 100 (refuses to redraw over an existing file)
    python -m src.market.email_test ours            # resumable: skips rows already done
    python -m src.market.email_test export-clay     # CSV to upload to Clay
    python -m src.market.email_test export-apollo   # CSV to upload in the Apollo web app (free plan has no API)
    python -m src.market.email_test report          # coverage and cost by method

Counted as a hit: an email at the shop's own domain, or a role inbox (info@, hello@ ...) the shop publishes.
Reported separately: own-domain only, since that is the stricter bar sellers care about.
Row-level output lives in git-ignored folders (data/processed, reports/outreach).
"""
from __future__ import annotations

import argparse
import csv
import random
import sys
import time

from dotenv import load_dotenv

from ..common.config import DATA_PROCESSED, ROOT

SEED = 20261213
N = 100
SHOPS = DATA_PROCESSED / "local_shops_vancouver.csv"
SAMPLE = DATA_PROCESSED / "email_test_100.csv"
CLAY_EXPORT = ROOT / "reports" / "outreach" / "shops_clay_upload.csv"
APOLLO_EXPORT = ROOT / "reports" / "outreach" / "shops_apollo_upload.csv"
COLS = ["licence", "vertical", "name", "address", "website", "website_how", "ours_email", "ours_email_kind",
        "ours_seconds", "ours_status", "apollo_email", "apollo_email_kind", "apollo_credits", "clay_email",
        "clay_email_kind", "clay_credits"]


def read(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write(rows: list[dict]) -> None:
    with open(SAMPLE, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows({c: r.get(c, "") for c in COLS} for r in rows)


def host(url: str) -> str:
    from urllib.parse import urlparse
    return (urlparse(url if "//" in url else f"https://{url}").hostname or "").lower().removeprefix("www.")


def email_kind(email: str, website: str) -> str:
    """own_domain | published_other (role inbox on free mail etc.) | '' when no email."""
    if not email:
        return ""
    dom = email.rsplit("@", 1)[-1].lower()
    site = host(website) if website else ""
    return "own_domain" if site and (dom == site or dom.endswith("." + site) or site.endswith("." + dom)) \
        else "published_other"


def sample() -> None:
    if SAMPLE.exists():
        raise SystemExit(f"{SAMPLE} exists; delete it on purpose to redraw")
    pool = [r for r in read(SHOPS) if r["tier"] == "core" and r["chain"] == "False" and r["has_trade_name"] == "True"]
    pick = random.Random(SEED).sample(sorted(pool, key=lambda r: (r["licence"], r["name"])), N)
    write(pick)
    by = {}
    for r in pick:
        by[r["vertical"]] = by.get(r["vertical"], 0) + 1
    print(f"drew {N} of {len(pool)} eligible shops -> {SAMPLE}")
    print(dict(sorted(by.items(), key=lambda kv: -kv[1])))


def ours(limit: int | None) -> None:
    load_dotenv(ROOT / ".env")
    from ..gtm.domains import find_website
    from ..gtm.pipeline import finders, new_fetch
    from ..gtm.sync import analyze_url
    search, judge = finders(True, True)
    print(f"search: {'on' if search else 'OFF'}, Claude judge: {'on' if judge else 'OFF'}")
    rows = read(SAMPLE)
    done = 0
    for r in rows:
        if r["ours_status"]:
            continue
        if limit is not None and done >= limit:
            break
        t0 = time.monotonic()
        try:
            site = find_website(r["name"], "vancouver", r["address"], new_fetch(), search, judge)
            r["website"], r["website_how"] = site["url"] or "", site.get("how") or ""
            if site["url"]:
                res = analyze_url(site["url"])
                email = (res.get("summary") or {}).get("business_email") or ""
                email = "" if email == "not_found" else email
                r["ours_email"], r["ours_status"] = email, f"site_{res['status']}"
                r["ours_email_kind"] = email_kind(email, res.get("final_url") or site["url"])
            else:
                r["ours_status"] = "no_website"
        except Exception as e:                      # keep going; the row is retried on the next run
            print(f"  {r['name'][:32]}: error {str(e)[:120]}")
            r["ours_status"] = ""
        r["ours_seconds"] = f"{time.monotonic() - t0:.0f}"
        done += 1
        write(rows)
        print(f"  {r['name'][:34]:<34} {r['ours_status'] or 'retry':<12} {r['website'][:40]:<40} {r['ours_email']}")
    print(f"processed {done}; Brave calls {getattr(search, 'calls', 0)}, Claude calls {getattr(judge, 'calls', 0)}")


def export_clay() -> None:
    rows = read(SAMPLE)
    CLAY_EXPORT.parent.mkdir(parents=True, exist_ok=True)
    with open(CLAY_EXPORT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["licence", "name", "address", "city", "province", "country", "domain"])
        for r in rows:
            w.writerow([r["licence"], r["name"], r["address"], "Vancouver", "BC", "Canada",
                        host(r["website"]) if r["website"] else ""])
    print(f"wrote {CLAY_EXPORT} ({len(rows)} shops)")


def export_apollo() -> None:
    """Column names Apollo's company CSV import maps on its own (upload in the Apollo web app; no API needed)."""
    rows = read(SAMPLE)
    APOLLO_EXPORT.parent.mkdir(parents=True, exist_ok=True)
    with open(APOLLO_EXPORT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Company Name", "Website", "Company Address", "Company City", "Company State",
                    "Company Country", "Licence"])
        for r in rows:
            w.writerow([r["name"], host(r["website"]) if r["website"] else "", r["address"], "Vancouver",
                        "British Columbia", "Canada", r["licence"]])
    print(f"wrote {APOLLO_EXPORT} ({len(rows)} shops)")


def report() -> None:
    rows = read(SAMPLE)
    n = len(rows)
    print(f"{n} shops; ours run on {sum(bool(r['ours_status']) for r in rows)}")
    print(f"  website found (ours): {sum(bool(r['website']) for r in rows)}")
    for m in ("ours", "apollo", "clay"):
        kinds = [r[f"{m}_email_kind"] for r in rows]
        if m != "ours" and not any(r[f"{m}_email"] or r.get(f"{m}_credits") for r in rows):
            print(f"  {m:6}: not run yet")
            continue
        own = kinds.count("own_domain")
        anyhit = own + kinds.count("published_other")
        print(f"  {m:6}: any usable email {anyhit}/{n}, own-domain {own}/{n}")
    union = sum(any(r[f"{m}_email"] for m in ("ours", "apollo", "clay")) for r in rows)
    print(f"  any method: {union}/{n}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["sample", "ours", "export-clay", "export-apollo", "report"])
    ap.add_argument("--limit", type=int)
    a = ap.parse_args(argv)
    {"sample": sample, "export-clay": export_clay, "export-apollo": export_apollo, "report": report}.get(a.step, lambda: ours(a.limit))()
    return 0


if __name__ == "__main__":
    sys.exit(main())
