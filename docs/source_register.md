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

Not available as licence data (covered by Google discovery only): Port Coquitlam, District of North Vancouver, West Vancouver, City of Langley, Pitt Meadows, White Rock.

## Planned sources (to be documented as implemented)

| Source | Status |
|---|---|
| Google Places API (New) | Separate Cloud project, key restricted to Places API (New) + PageSpeed Insights API. Pipeline built and tested on simulated responses only. Not yet called. |
| PageSpeed Insights API | Enabled. Phase 2. |
| BC Address Geocoder (DataBC) | Phase 2, for licence addresses without coordinates. |
| Restaurant-owned websites | Phase 2. |
| Local news (Scout, Noms, Daily Hive, etc.) | Shortlist and deep-dive only. |
