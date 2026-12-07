# Source Register

Every external source used by the project, what it provides, and how it may be used. Updated as sources are added.

## Market context

### Owner.com Canadian pricing page
- **URL:** https://www.owner.com/ca/pricing
- **Accessed:** 2026-11-25
- **Type:** Vendor marketing page (public)
- **Findings (verified from the page):**
  - Owner sells to Canadian restaurants, with prices in CAD.
  - Flexible plan: C$299/month plus a 5% restaurant fee per order.
  - Flat plan: C$599/month with no additional restaurant fee; the page recommends it for restaurants with C$7k+ in monthly online sales. Multi-location rates available.
  - Guests pay a 5% order support fee on both plans.
  - Included: AI-optimized website, online ordering, branded mobile app, automated SEO pages, loyalty and rewards, AI-powered marketing (email), direct catering orders, setup and migration, chargeback protection, 24/7 support.
  - SMS marketing is not yet available for Canadian restaurants (email marketing is live).
- **Use in project:** Confirms Metro Vancouver is an active Owner market, not a hypothetical one. Product list defines which prospect signals are relevant. Pricing tiers inform the "account value" category (a restaurant needs meaningful online order volume for the Flat plan to make sense).
- **Limitations:** Vendor marketing; pricing may change. No Canadian customers are named on the page.

### Owner-built website fingerprint
- **URLs:** https://metropizza.com, https://cyclonoodles.com (Owner customers named on the pricing page)
- **Accessed:** 2026-11-25
- **Findings (verified):** both sites load assets from `static-content.owner.com`, link to `owner.com`, and link app downloads on `*.app.ordersave.com`.
- **Use in project:** gate check to exclude restaurants already using Owner (`config/fingerprints.yaml`).
- **Limitations:** based on two sites; a customer using only Owner ordering on a separately built site may not match.

## Municipal business licence data

Open government data: may be stored and published with attribution. Endpoints first researched for the earlier Cogsr licence scanner and re-verified against live layer metadata on 2026-11-25. Contact fields (phone, email) are deliberately not collected.

| City | Platform | Restaurant filter | Dated? | Restaurant records (2026-11-25) | Notes |
|---|---|---|---|---:|---|
| Vancouver | Opendatasoft | business type Restaurant / Limited Service Food Establishment | Yes | 10,723 (multi-year) | Includes employee counts, local area, coordinates. Licence statuses include Pending (pre-opening) and Gone Out of Business. |
| Burnaby | ArcGIS MapServer | `LICENCE_TYPE_NAME LIKE 'RESTAURANT%'` | No | 754 | New licences detected by first appearance only. |
| New Westminster | ArcGIS FeatureServer | NAICS 7225 | Yes | 276 | Application and approval dates. |
| Coquitlam | ArcGIS FeatureServer | `Restaurant Sales` | Yes | 431 | The layer repeats each licence ~33× (only the internal row id differs); de-duplicated on fetch. Renewals are batch-dated on the 1st of the month. |
| Port Moody | ArcGIS FeatureServer | `FOOD & BEVERAGE` | Yes | 100 | No address field. Some licences listed twice. |
| Maple Ridge | ArcGIS MapServer | `FOOD & BEVERAGE SERVICES` | Yes | 170 | Covers the past ~12 months of issue dates. |
| Surrey | ArcGIS FeatureServer | category contains Restaurant / Food Primary / Eating / Café / Coffee | No | 1,692 | No dates; new businesses detected by first appearance. |
| Township of Langley | ArcGIS FeatureServer | NAICS 7225 | No | 351 | `Approved_Date` field exists but is empty. |
| Delta | ArcGIS FeatureServer | NAICS 7225 | No | 215 | No dates. |
| Richmond | Monthly PDF | NAICS 7225 | Yes | deferred | 4–6 week lag; PDF parser not yet built. |
| City of North Vancouver | Monthly PDF | text match | No | deferred | Cumulative list, no dates. |

**Undated cities in the weekly CRM pipeline (2026-12-07):** Burnaby, Surrey, Township of Langley and Delta count a licence as new when it isn't in the 2026-11-25 list. That list is committed as hashes only (`config/licence_baseline.json`: licence id, name + house number, and name), so the job needs no storage and no business names are published.

**Beyond Metro Vancouver (added 2026-12-07, CRM pipeline only).** Only the last 400 days are downloaded, and only the mapped fields.

| City | Platform | Restaurant filter | Date used | New restaurant licences, 45 days to 2026-12-07 | Licence / notes |
|---|---|---|---|---:|---|
| Calgary | Socrata (`vdjc-pybd`) | `FOOD SERVICE - PREMISES`, without a retail dealer licence | `first_iss_dt` (first issued) | 61 | Open Government Licence – City of Calgary. |
| Edmonton | Socrata (`qhi4-bdpu`) | `Restaurant or Food Service` | `originalissuedate` | 47 | Open Government Licence – City of Edmonton. Active licences only. |
| Toronto | CKAN datastore (Municipal Licensing & Standards) | `EATING OR DRINKING ESTABLISHMENT` (includes bars) | `Issued` | 153 | Open Government Licence – Toronto. The table also has owner names and phone numbers; those columns are never requested. Cancelled licences skipped. |

Counts are after removing national chains.

Not available as licence data (covered by Google discovery only): Port Coquitlam, District of North Vancouver, West Vancouver, City of Langley, Pitt Meadows, White Rock.

## Data sources in use

| Source | Use | Limits |
|---|---|---|
| Google Places API (New) | Discovery (free IDs-only Text Search), screening (Details Pro), website lookup (Details Enterprise). Separate Cloud project; key restricted to Places API (New) + PageSpeed Insights. November 2026 usage: 398 IDs-only searches, 3,409 Pro, 188 Enterprise calls. | Content cached in `google_cache` and purged after 30 days; never committed or published. `websiteUri` is used only to reach the restaurant's own site. |
| PageSpeed Insights API | Mobile Lighthouse performance score per collected site; Lighthouse SEO score and failed audits (`--category seo`, 2026-11-27) | One run per site, so scores vary between runs. Performance has low weight in the model; SEO is descriptive only. |
| Live Google web search (Claude in Chrome) | 2026-11-27: re-check of the 23 baseline restaurants with no Google match or no website on their listing; searched by trade name and address only, never by a licensee's personal name | Recorded in `data/manual/baseline_website_check.csv`. Top results only; a site that ranks poorly could still be missed. |
| Restaurant-owned websites | Homepage plus up to 6 relevant subpages; Order buttons followed to identify platforms | robots.txt respected; blocked sites recorded (`http_403`), never worked around. Saved HTML is local only. JavaScript-only sites are under-read. |
| Live browser re-check (Claude in Chrome) | 2026-11-26: the 26 "not found" signals for the research top 10, on rendered pages | A second automated method, not human verification. |
| Anthropic Claude API (`claude-opus-5-5`) | Live tool only (`src/live/brief.py`): writes the rep brief and email from the rule-based signals plus up to 12,000 characters of page text. Structured output; every key fact must carry a quote, which code checks against the fetched pages. | Only public website text is sent. Each brief costs about 5 cents; the app caps briefs at 60 a day. A real quote doesn't guarantee the point built on it adds nothing (7 of 108 points went further than their quote in the 2026-11-28 eval). |
| Streamlit Community Cloud | Hosts the live app | Requests come from cloud servers, which some restaurant sites don't answer (e.g. Uncle Fatih's); the app gives up after 45 s and says so. Nothing a visitor looks up is stored. |

## Deep-dive and verification sources

### Richmond Sentinel: Uncle Fatih's Pizza profile
- **URL:** https://www.richmondsentinel.ca/article-detail/39762/uncle-fatihs-pizza-a-taste-you-can-enjoy-everyday
- **Accessed:** 2026-11-26 (found by the analyst, URL confirmed by web search)
- **Findings:** established 2004; the owner states the business is not a franchise; Richmond location opened October 2023.
- **Use:** ownership_model = corporate_owned (verified).

### Big Way Hot Pot ownership
- **URLs:** https://www.restaurantbusinessonline.com/emerging-brands/big-way-brings-fast-casual-take-hot-pot ; https://www.castanetkamloops.net/news/Business/612011/Why-a-China-restaurant-giant-is-investing-US43M-in-BCs-Big-Way-Hot-Pot
- **Accessed:** 2026-11-26 (search results)
- **Findings:** a co-founder said there were no immediate franchise plans and expansion would be company-owned (around 2024); Jiumaojiu International invested US$43M for a 39% stake.
- **Use:** ownership_model = corporate_owned (partially verified; the quote may be dated).

### Brygid (online ordering vendor)
- **URLs:** https://brygid.com/ , https://brygid.com/features/ , https://brygid.com/services/
- **Accessed:** 2026-11-27
- **Findings:** Brygid Technologies Corp, Vancouver; "over 20 years" in business; custom websites, account manager, live order-monitoring call centre; loyalty and gift cards through partners (Paytronix, Fishbowl, GiveX, eWord of Mouth); DoorDash Drive / Uber Direct delivery; POS-agnostic; payments through the restaurant's own processor; pricing quote-based (not published).
- **Use:** incumbent comparison in the Uncle Fatih's deep-dive; `brygid` fingerprint (`brygid.online`, `/zgrid/` paths, `go.jsp?ubereats` delivery redirect).
- **Limitations:** vendor marketing. A claimed "300% increase" in order volume is unverified and not used.

### Owner.com Canadian pricing (re-checked)
- **Accessed:** 2026-11-27. Same plans as recorded above (C$299 + 5% per order, or C$599 flat; guests pay a 5% order support fee; SMS not yet available in Canada).
