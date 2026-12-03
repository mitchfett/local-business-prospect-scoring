# What a typical Vancouver restaurant looks like online

*A random-sample benchmark for the prospect model. Data collected 2026-11-26/27. Scoring model v1.3.*

## Why a baseline

The research sample (78 businesses) was chosen on purpose: multi-location groups, takeout-heavy cuisines, and newly licensed restaurants. That is the right sample for finding prospects, but the wrong one for describing the market. A targeted sample cannot say what share of restaurants use Toast, or whether the model's scores are higher than they would be for an average restaurant.

So we drew a simple random sample from a complete list of restaurants and put it through exactly the same pipeline.

## How the sample was drawn

| Step | Count |
|---|---:|
| City of Vancouver open-data business licences, type Restaurant or Limited Service Food Establishment, current licence year, status Issued, one record per name + address | **3,015** |
| Random draw (fixed seed `20261126`) | 100 |
| National chains (kept in the sample, fail the scoring gate) | 18 |
| International franchise brands (Barcelos, CoCo Fresh Tea, Zaatar W Zeit, a Fairmont hotel restaurant) | 4 |
| Not restaurant premises (curling club, cinema concession, supermarket) | 3 |
| Over 15 locations (Trees Organic Coffee, 17 stated) | 1 |
| **In scope for Owner: independents and small groups** | **74** |

Rules were fixed before drawing. Three picks turned out to be out of scope in ways the rules did not catch. They were **kept and flagged, not redrawn**, because redrawing after seeing the results lets the analyst shape the sample.

## Findings

### 1. About one in three in-scope restaurants has no real website

| Online presence (74 in-scope) | Count | Share |
|---|---:|---:|
| **Own website** | **50** | **68%** |
| &nbsp;&nbsp;read by the collector | 36 | |
| &nbsp;&nbsp;JavaScript-only (exists, but not readable by the collector) | 5 | |
| &nbsp;&nbsp;found only on the live re-check (Google match failed or listing had no link) | 9 | |
| **No real website** | **23** | **31%** |
| &nbsp;&nbsp;placeholder, parked domain, unfinished template, or another business's site | 6 | |
| &nbsp;&nbsp;"website" is just an ordering-app page (Zomi, Qooway, Hey Eats) | 4 | |
| &nbsp;&nbsp;only social, delivery-app or directory pages found on the live re-check | 13 | |
| **Could not determine** (trading name not identifiable from the licence) | 1 | 1% |

**How this was checked.** The first pass relied on Google Places: 8 licences could not be matched to a listing and 15 listings had no website link. Treating all of those as "no website" would have overstated the gap, so every one of the 23 was re-checked with a live Google search on its trade name and address (2026-11-27, `data/manual/baseline_website_check.csv`). 9 turned out to have their own site; 13 showed only Instagram, Facebook, delivery-app or directory pages; 1 could not be identified.

So **23 of 74 (31%) have no real website**: they rely on social pages, delivery apps, an ordering-app page or a placeholder. Owner's AI website and SEO pages are aimed directly at this group. A further lesson for the pipeline: **Google Places misses about 40% of the websites of restaurants it can't match or that leave the field blank** (9 of 23), so a "no website" signal from Places alone should be treated as unconfirmed.

### 2. No ordering platform dominates

Of the 74, **24 (32%) offer direct online ordering**. Those 24 use **16 different platforms**:

| Platform | Restaurants |
|---|---:|
| Toast, Zomi, Square, own on-site cart | 3 each |
| Brygid, Clover, GloriaFood, DI Develop, Lightspeed, Shopify, TouchBistro, Wix, Qooway, Hey Eats, DoorDash Storefront, unidentified subdomain | 1 each |

This corrects an impression from the research sample, where Toast and Brygid appeared most often. That sample over-represents pizza chains, and Brygid is strong in pizza. In the general population the competition is **fragmentation and no ordering at all**, not one incumbent.

4 more restaurants send customers only to delivery apps, and 16 show no online ordering of any kind.

### 3. Retention tools are almost absent

Among the 51 restaurants whose sites could be checked:

| Tool | Found | Share |
|---|---:|---:|
| Loyalty program | 2 | 4% |
| Email or newsletter sign-up | 13 | 25% |
| Links to DoorDash / Uber Eats / Skip on own site | 12 | 24% |

Owner bundles loyalty and automated email marketing into every plan. In this market, those tools are a near-greenfield gap, not a feature-for-feature fight.

*Caveat: "not found" means not found on the pages collected (up to 7 per site). A live browser re-check of the research sample found the collector misses about 1 in 12 tools (22 of 24 "not found" claims held up).*

### 4. Most sites leave basic restaurant SEO undone

Owner sells SEO-optimised websites and menu pages, so the 51 readable sites were checked for the things that decide whether Google understands a restaurant (`src/extraction/seo.py`, offline on the saved pages). These checks are descriptive only; they are not part of the score, which was fixed before they existed.

| Check (51 readable sites) | Count | Share |
|---|---:|---:|
| Menu readable as text on the site | 30 | 59% |
| Menu only as a PDF, an image, or a script-loaded widget | 6 | 12% |
| No menu found on the saved pages | 11 | 22% |
| Menu link found but format unclear | 4 | 8% |
| Restaurant structured data (schema.org `Restaurant` / `LocalBusiness`) | 13 | 25% |
| Homepage meta description | 33 | 65% |

Put together with finding 1, **only 30 of the 74 in-scope restaurants (41%) have their own website with a menu Google can read as text**, and **three in four readable sites give Google no structured restaurant data** (hours, address, cuisine, menu) beyond what is on their Google listing.

Google's own Lighthouse SEO audit (via PageSpeed Insights) was also run on every readable site. The median score was **92 / 100** (50 sites measured; one returned an error), and 10 sites scored below 90. The most common failures were a missing meta description (17 sites), vague link text such as "click here" (9) and images without alt text (6). It checks generic technical basics (a title, a meta description, crawlable links, a mobile viewport), which website builders handle automatically, so it says little about whether a restaurant is found. The restaurant-specific checks above are the more useful measure.

### 5. Zero Owner customers found

None of the ~110 readable sites across both samples carried the Owner fingerprint (assets from `static-content.owner.com`, app links on `*.app.ordersave.com`, verified on two named Owner customers). With samples this size, this does not prove Owner has no Vancouver customers. It does suggest penetration is low.

### 6. The model scores targeted prospects higher than random restaurants, but modestly

| | Random baseline (74) | Research sample, established (57 scored) |
|---|---:|---:|
| Median score | 56.9 | 61.0 |
| High tier (70+) | 1 (West Oak) | 4 |
| Median mobile PageSpeed | 63 | 71 |

The gap is real but small. Part of it is built in: the research sample deliberately included multi-location groups, and location count is 60% of the "account value" category. This is a sanity check, not validation. Validating the model needs outcome data (which prospects actually bought), which this project does not have.

## Limitations

- City of Vancouver only; the rest of Metro Vancouver may differ.
- Licence data includes businesses that hold a licence but may have closed recently.
- Websites were read from saved HTML. JavaScript-heavy sites are under-read; a live browser check is more accurate but was only applied to the research top 10.
- One sample of 100. Shares have wide uncertainty (roughly ±10 points at this size).

## Reproduce

```
python -m src.collection.baseline          # draw (refuses to redraw)
python -m src.collection.lookup            # Google match for licences (free IDs-only search + Enterprise details)
python -m src.collection.websites          # polite collection, robots.txt respected
python -m src.collection.order_links
python -m src.collection.pagespeed
python -m src.extraction.digest            # then AI-assisted review, excerpts checked by src.extraction.verify
python -m src.scoring.build
python -m src.scoring.score --version v1.3
```
