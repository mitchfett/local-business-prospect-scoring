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

## Planned sources (to be documented as implemented)

| Source | Status |
|---|---|
| Google Places API (New) | Key set up (separate Cloud project, restricted to Places API (New) + PageSpeed Insights API). Not yet called. |
| PageSpeed Insights API | Enabled. Not yet called. |
| Municipal business licence data (11 cities) | Endpoints known from prior work; adapters to be rebuilt and tested in Phase 1. |
| BC Address Geocoder (DataBC) | To be evaluated in Phase 1. |
| Restaurant-owned websites | Phase 2. |
| Local news (Scout, Noms, Daily Hive, etc.) | Shortlist and deep-dive only. |
