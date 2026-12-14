"""Count independent local shops in Vancouver by vertical: a market size for a shop product such as Pixel Punch.

Source: City of Vancouver open data business licences (current folder year, status Issued).
Each business + address is counted once. Shops are put into a vertical by keywords in the trade name, falling back
to the licence type. Chains (config/chains.yaml, a short list of shop chains below, or any brand with 10+ Vancouver
locations) are counted but kept apart from independents.

Limits: name keywords only (spot check of ~100 names was nearly all right; "Other quick-service food" also holds
mini marts and butchers); the data does not say whether a business has a storefront, so home-based salons and
mobile groomers are included; City of Vancouver only.

Usage:
  python -m src.market.local_shops            # download (cached per day) and print counts
  python -m src.market.local_shops --file data/raw/market/vancouver-2026-12-13.json

Writes data/processed/local_shops_vancouver.csv (git-ignored: licence names can be a person's name). Publish
aggregates only.
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import json
import re
from pathlib import Path

from ..common.config import DATA_PROCESSED, DATA_RAW, load_yaml
from ..common.http import PoliteSession

URL = "https://opendata.vancouver.ca/api/explore/v2.1/catalog/datasets/business-licences/exports/json"
LICENCE_TYPES = ["Restaurant", "Limited Service Food Establishment", "Beauty Services", "Retail Dealer",
                 "Retail Dealer - Food", "Animal Services", "Personal Services", "Health Enhancement Services",
                 "Fitness Centre", "Laundry Services", "Liquor Establishment"]
FIELDS = ("licencenumber,businessname,businesstradename,businesstype,businesssubtype,unit,house,street,"
          "postalcode,localarea,numberofemployees,issueddate")

SHOP_CHAINS = ["starbucks", "blenz", "waves coffee", "second cup", "bean around the world", "cobs", "chatime",
               "coco fresh", "gong cha", "share tea", "sharetea", "presotea", "the alley", "yi fang", "booster juice",
               "jugo juice", "freshii", "cold stone", "dairy queen", "marble slab", "menchies", "great clips",
               "first choice haircutters", "supercuts", "chatters", "magicuts", "fantastic sams", "petsmart",
               "pet valu", "bosleys", "indigo", "chapters", "lululemon", "aritzia", "shoppers drug mart",
               "london drugs", "fresh slice", "theventi", "7 eleven", "circle k", "esso", "petro canada", "uniqlo", "h&m", "zara"]

# Ordered: first match wins. (vertical, fit tier, pattern on the normalised name)
RULES = [
    ("Bubble tea", "core", r"\b(bubble tea|boba|tea house|teahouse|milk tea|tea bar|tea shop)\b"),
    ("Coffee / cafe", "core", r"\b(coffee|cafe|caf|espresso|roaster|roasters|latte|kaffe|kafe)\b"),
    ("Bakery / dessert", "core", r"\b(bakery|bakeshop|bake shop|patisserie|boulangerie|donut|doughnut|cake|cakes|"
                                 r"pastry|pastries|bagel|bagels|croissant|cookie|cookies|dessert|desserts|mochi|churro)\b"),
    ("Ice cream / gelato", "core", r"\b(ice cream|gelato|gelateria|frozen yogurt|froyo|creamery|soft serve)\b"),
    ("Juice / smoothie", "core", r"\b(juice|juicery|smoothie|smoothies|acai)\b"),
    ("Pizza", "core", r"\b(pizza|pizzeria|pizzas)\b"),
    ("Deli / sandwich", "core", r"\b(deli|delicatessen|sandwich|sandwiches|sub|subs|banh mi|panini)\b"),
    ("Barber", "core", r"\b(barber|barbers|barbershop|barbering|barbero|fade|fades)\b"),
    ("Nail salon", "good", r"\b(nail|nails|manicure|pedicure)\b"),
    ("Hair salon", "good", r"\b(hair|salon|salons|stylist|styling|blowout|blow dry|beauty bar)\b"),
    ("Pet grooming", "good", r"\b(groom|grooming|groomer|groomers|dog wash|pet spa|doggy)\b"),
    ("Florist", "good", r"\b(florist|flower|flowers|floral|blooms)\b"),
    ("Bookstore", "good", r"\b(book|books|bookstore|bookshop)\b"),
    ("Car wash", "good", r"\b(car wash|carwash|auto spa|detailing)\b"),
]
RULES_RX = [(v, t, re.compile(p)) for v, t, p in RULES]
TYPE_FALLBACK = {
    "Limited Service Food Establishment": ("Other quick-service food", "core"),
    "Restaurant": ("Full-service restaurant", "fair"),
    "Liquor Establishment": ("Bar / pub", "fair"),
    "Retail Dealer - Food": ("Specialty food retail", "fair"),
    "Fitness Centre": ("Fitness studio / gym", "fair"),
    "Health Enhancement Services": ("Spa / wellness", "fair"),
    "Laundry Services": ("Laundromat / dry cleaner", "fair"),
}
BOUTIQUE = re.compile(r"\b(boutique|clothing|apparel|fashion|vintage|thrift|consignment|gift|gifts|jewel|jewelry|"
                      r"jewellery|shoes|toys|toy|stationery|records|vinyl|comics|games|plants|plant shop|candle)\b")
EXCLUDE = re.compile(r"\b(online|ecommerce|e commerce|wholesale|import|export|distribut\w*|holdings|consult\w*|"
                     r"school|academy|hospital|cafeteria|catering|food truck|commissary)\b")
TIER_ORDER = {"core": 0, "good": 1, "fair": 2}


def words(s: str | None) -> str:
    return " ".join(re.sub(r"[^a-z0-9& ]", " ", (s or "").lower().replace("'", "")).split())


def download() -> Path:
    path = DATA_RAW / "market" / f"vancouver-{dt.date.today().isoformat()}.json"
    if path.exists():
        return path
    year = dt.date.today().strftime("%y")
    types = ",".join(f"'{t}'" for t in LICENCE_TYPES)
    resp = PoliteSession().get(URL, params={"select": FIELDS, "where":
                               f"folderyear='{year}' and status='Issued' and businesstype in ({types})"}, timeout=120)
    resp.raise_for_status()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(resp.text, encoding="utf-8")
    return path


def classify(rows: list[dict], chains: list[str]) -> list[dict]:
    shops: dict[tuple, dict] = {}
    for r in rows:
        name = r.get("businesstradename") or r.get("businessname") or ""
        addr = f"{r.get('unit') or ''} {r.get('house') or ''} {r.get('street') or ''}".strip().upper()
        shops.setdefault((words(name), addr), {**r, "_name": name})
    brand = lambda s: " ".join(words(s["_name"]).split()[:3])
    locs = collections.Counter(brand(s) for s in shops.values())

    out = []
    for s in shops.values():
        n, btype = words(s["_name"]), s.get("businesstype")
        if EXCLUDE.search(n):
            continue
        vertical, tier = next(((v, t) for v, t, rx in RULES_RX if rx.search(n)), (None, None))
        if vertical is None:
            if btype == "Retail Dealer" and BOUTIQUE.search(n):
                vertical, tier = "Boutique / gift retail", "good"
            elif btype == "Beauty Services" and s.get("businesssubtype") == "Barber Shop or Beauty Salon":
                vertical, tier = "Hair salon", "good"
            elif btype == "Animal Services" and s.get("businesssubtype") != "Animal Clinic / Hospital":
                vertical, tier = "Pet services (other)", "fair"
            elif btype in TYPE_FALLBACK:
                vertical, tier = TYPE_FALLBACK[btype]
            else:
                continue
        n_locs = locs[brand(s)]
        out.append({"licence": s.get("licencenumber"), "vertical": vertical, "tier": tier,
                    "chain": any(n.startswith(c) for c in chains) or n_locs >= 10,
                    "multi_location": 3 <= n_locs < 10, "name": s["_name"],
                    "has_trade_name": bool(s.get("businesstradename")),
                    "address": " ".join(x for x in (s.get("house"), s.get("street")) if x), "licence_type": btype,
                    "licence_subtype": s.get("businesssubtype"), "local_area": s.get("localarea"),
                    "employees": s.get("numberofemployees")})
    return out


def report(out: list[dict]) -> None:
    agg: dict[tuple, collections.Counter] = collections.defaultdict(collections.Counter)
    for o in out:
        a = agg[(o["tier"], o["vertical"])]
        a["all"] += 1
        a["chain" if o["chain"] else "indep"] += 1
        a["multi"] += (not o["chain"]) and o["multi_location"]
    print(f"{'tier':5} {'vertical':28} {'all':>5} {'chain':>6} {'indep':>6} {'3-9 locs':>9}")
    totals = collections.Counter()
    for (t, v), a in sorted(agg.items(), key=lambda kv: (TIER_ORDER[kv[0][0]], -kv[1]["indep"])):
        print(f"{t:5} {v:28} {a['all']:5} {a['chain']:6} {a['indep']:6} {a['multi']:9}")
        totals[t] += a["indep"]
    print("independent shops by tier:", dict(totals))
    target = [o for o in out if not o["chain"] and o["tier"] in ("core", "good")]
    print("core+good independents by area:", collections.Counter(o["local_area"] for o in target).most_common(8))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", type=Path, help="use a saved licence JSON instead of downloading")
    args = ap.parse_args()
    path = args.file or download()
    rows = json.loads(path.read_text(encoding="utf-8"))
    chains = [words(c) for c in load_yaml("chains")["chains"]] + SHOP_CHAINS
    out = classify(rows, chains)
    print(f"{path.name}: {len(rows)} licence rows, {len(out)} shops classified")
    report(out)
    DATA_PROCESSED.mkdir(parents=True, exist_ok=True)
    dest = DATA_PROCESSED / "local_shops_vancouver.csv"
    with open(dest, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    print(f"wrote {dest}")


if __name__ == "__main__":
    main()
