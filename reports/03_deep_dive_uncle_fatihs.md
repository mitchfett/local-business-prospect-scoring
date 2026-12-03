# Deep-dive: Uncle Fatih's Pizza

*Top-ranked prospect in the research sample (score 78.4 / 100, High tier, high evidence confidence; model v1.3). Evidence collected 2026-11-26/27.*

## Summary

Uncle Fatih's is a 12-location, company-operated Vancouver pizza brand that already has online ordering. It ranks #1 because it is a large, takeout-heavy account with one decision-maker, **not** because it lacks technology. The opportunity for Owner is a **displacement sale against Brygid**, a Vancouver-based ordering vendor with 20+ years in the market. The case for switching rests on what Uncle Fatih's does *not* have today: loyalty, email marketing, a branded app, and one site that ranks across all 12 locations.

## What we know (with evidence status)

| Signal | Value | Evidence |
|---|---|---|
| Locations | 12 (11 in Metro Vancouver + Calgary) | **Verified**: "12 locations to serve you." on own site; one Brygid ordering sub-site per location, including `calgary.unclefatih.com` |
| Ownership | Company-operated, not franchised; first shop 2004 | **Verified**: [Richmond Sentinel, Oct 2023](https://www.richmondsentinel.ca/article-detail/39762/uncle-fatihs-pizza-a-taste-you-can-enjoy-everyday), owner quoted that it is not a franchise |
| Online ordering | Direct, on Brygid | **Verified**: "Start An Online Order" links to 12 `*.unclefatih.com/zgrid/...` sites (Brygid's platform paths) |
| Delivery apps | On Uber Eats, but **not linked** from own site | Live browser check 2026-11-26: no DoorDash/Uber Eats/Skip links on any of 6 pages; Uber Eats store found by web search |
| Loyalty program | None found | Live browser check: none on any page |
| Email capture | None found | Live browser check: no sign-up form on any page |
| Branded app | None found | Not found on collected pages |
| Gift cards | In store, reloadable, redeemable online | Own site (catering FAQ) |
| Catering | By email only | "please email us at catering@…" |
| Mobile PageSpeed | 62 / 100 | Google PageSpeed Insights (Lighthouse 13.6, mobile) |
| Search basics | Menu is readable HTML text; **no structured restaurant data** (schema.org); no H1 heading on the homepage; no per-location pages found on the main site (each location lives on its Brygid ordering sub-site) | Saved pages, `src/extraction/seo.py` (5 pages checked). Lighthouse SEO 100 / 100, which shows the generic basics are fine; the gaps are restaurant-specific. |
| Customer-experience (reviews) | Not assessed | Deferred: Google review content cannot be stored under Places API terms |

## The incumbent: Brygid

From Brygid's own website ([brygid.com](https://brygid.com/), [features](https://brygid.com/features/), [services](https://brygid.com/services/)):

- **Vancouver company** (Brygid Technologies Corp, Howe Street), "over 20 years" serving restaurants across North America.
- **Service-heavy model:** custom website design, a dedicated account manager, live call-centre agents who monitor orders, unlimited free menu updates.
- **Integrations, not built-in marketing:** loyalty and gift cards come through partners (Paytronix, Fishbowl, GiveX, eWord of Mouth). Delivery comes via DoorDash Drive and Uber Direct. Email marketing is not described.
- **POS-agnostic:** sends orders to any internet-connected POS; payments go through the restaurant's own processor.
- **Pricing not published** ("variable pricing plans", quote on request).
- In our data Brygid powers **5 of the 60 established research-sample businesses, 4 of them pizza chains** (Pizza 64, Uncle Fatih's, Pizza Factory, HellCrust), but only 1 of 74 random Vancouver restaurants.

## Owner vs Brygid for this account

| Need | Uncle Fatih's today (Brygid) | Owner (per [owner.com/ca/pricing](https://www.owner.com/ca/pricing)) |
|---|---|---|
| Direct online ordering | Yes, 12 separate per-location sites | Yes, included |
| Website / SEO | Own brand site + 12 separate ordering sub-sites; no structured data or location pages for "pizza near me" searches; PageSpeed 62 | AI-optimized website + automated SEO pages, included |
| Loyalty | **None visible** (Brygid offers partner integrations; none in use on the site) | Included in every plan |
| Email marketing | **No sign-up anywhere** | Automated email campaigns included (SMS not yet in Canada) |
| Branded mobile app | **None** | Included |
| Catering | Email inbox | Direct catering orders included |
| Delivery | Own delivery + a separate Uber Eats store | Delivery product exists (not reviewed here) |
| Service | Account manager + live order monitoring | 24/7 support, setup & migration included |
| Price | Unknown (quote-based) | C$299/mo + 5% per order, or C$599/mo flat; "special rates" for multi-location; guests pay a 5% order support fee |

## The pitch (hypothesis to test in discovery)

**Lead with retention, not ordering.** Uncle Fatih's ordering already works, and attacking it invites a "we're fine" response. The gap is that **12 locations of pizza demand produce no customer list**: no loyalty, no email capture, no app. Every repeat customer is anonymous, and some of that demand leaks to Uber Eats, where the restaurant pays commission and doesn't own the customer.

Suggested framing: *"You've built a 12-location brand with direct ordering. Right now none of those orders turn into a customer you can bring back. Owner adds loyalty, automated email and a branded app on the ordering you already have, so direct orders grow without you paying more marketplace commission."*

## Discovery questions

1. What share of orders are direct vs Uber Eats today, by location? (Sizes the commission at stake and which plan fits.)
2. What do you pay Brygid per month or per order across the 12 sites, and what does the call-centre order monitoring do for you?
3. Have you tried loyalty or email before? Why isn't it on the site? (Brygid offers integrations; the answer tells us whether it's cost, effort or priority.)
4. How do customers find you online: brand search, or "pizza near me"? (Tests the SEO angle across 12 neighbourhoods.)
5. Is Calgary the start of an Alberta expansion? (Growth makes a scalable platform more valuable.)
6. Who decides on technology, and when does the Brygid arrangement renew?

## Risks to the deal

- **Switching cost:** 12 live ordering sites, menus and staff habits. Brygid's account management and live order monitoring are a real service a migration must match.
- **Local relationship:** the incumbent is a Vancouver company, possibly with a long relationship.
- **Price at scale:** if billed per location at list price, the flat plan would be about C$7.2k/month across 12 locations. Multi-location rates are not published, so this needs a real quote.
- **Guest fee:** Owner's 5% guest order-support fee could be a sensitivity for a value-priced pizza brand.

## What would change the recommendation

- If order volume per location is low, the flat plan does not pay back. Then the Flex plan, or a pilot on 1–2 locations, is the realistic entry.
- If Uncle Fatih's already runs loyalty in-store through a Brygid partner (not visible online), the retention gap is smaller than it looks.
- Customer reviews (deferred) could surface service or ordering problems that strengthen or weaken the case.

## Comparable accounts in the sample

The same Brygid displacement playbook applies to **Pizza 64** (franchise system, already has Brygid loyalty rewards; delivery button hands off to Uber Eats), **Pizza Factory** (no loyalty or email found) and **Captain's Oven Pizza** (5 locations, Brygid, found in the random baseline): a pizza-and-Brygid cluster that could be worked as one campaign. (HellCrust also runs on Brygid but is above the 15-location gate.)
