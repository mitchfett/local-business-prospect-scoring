# What a typical Vancouver restaurant looks like online

*A random-sample benchmark for the prospect model. Data collected 2026-11-26/27. Scoring model v1.2.*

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

### 1. Half of in-scope restaurants have no usable website of their own

| Online presence (74 in-scope) | Count | Share |
|---|---:|---:|
| Readable own website | 36 | 49% |
| No Google listing matched the licence | 8 | 11% |
| Google listing has no website | 8 | 11% |
| Placeholder, parked domain, unfinished template, directory page, or another business's site | 6 | 8% |
| "Website" is just an ordering-app page (Zomi, Qooway, Hey Eats) | 4 | 5% |
| Site is JavaScript-only (not readable by the collector) | 5 | 7% |
| Site blocked automated requests, returned 404, or listed only social/marketplace pages | 7 | 9% |

Roughly **one in three in-scope restaurants (26 of 74) has no real website at all**: no listing, no site, a placeholder, or an ordering page standing in for a site. Owner's AI website and SEO pages are aimed directly at this group.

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

### 4. Zero Owner customers found

None of the ~110 readable sites across both samples carried the Owner fingerprint (assets from `static-content.owner.com`, app links on `*.app.ordersave.com`, verified on two named Owner customers). With samples this size, this does not prove Owner has no Vancouver customers. It does suggest penetration is low.

### 5. The model scores targeted prospects higher than random restaurants, but modestly

| | Random baseline (74) | Research sample, established (57 scored) |
|---|---:|---:|
| Median score | 56.9 | 60.6 |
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
python -m src.scoring.score --version v1.2
```
