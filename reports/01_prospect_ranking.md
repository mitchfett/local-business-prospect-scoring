# Prospect ranking: Metro Vancouver restaurants for Owner.com

*Research sample of 78 businesses, scored with model v1.3. Evidence collected 2026-11-25 to 27.*

## What this is

An exploratory prioritisation of which independent restaurants and small groups in Metro Vancouver look like strong prospects for Owner.com's platform (website, online ordering, app, loyalty, email marketing). **It ranks prospects; it does not predict who will buy.** There is no outcome data yet to validate it against.

## Sample

| Lane | Businesses | How chosen |
|---|---:|---|
| Established groups | 15 | Non-chain brands with 3+ locations found in Google Places discovery |
| Established singles | 45 | Stratified random draw (40% City of Vancouver, 60% rest of Metro) from takeout-heavy cuisine searches |
| New openings | 18 | Random draw from recently issued or pending municipal business licences in 5 cities |

4 failed the gate: HellCrust (over 15 locations), La Pino'z (international franchise), a brewery, and one wrong Google match. 74 were scored.

## Model (fixed before scoring)

Weights and rules were committed in `config/scoring.yaml` **before any score was computed** (commit `16a5c55`). Later versions changed the data, never the rules:

| Category | Weight | What it measures |
|---|---:|---|
| Digital gap | 35% | Ordering setup (marketplace-only scores highest, POS-native ordering lowest), missing loyalty/email, slow mobile site |
| Account value | 30% | Location count, growth evidence (new market, franchising, new licence) |
| Model fit | 25% | Takeout orientation; decision structure (independent or corporate group = one decision-maker) |
| Customer experience | 10% | Deferred (neutral for all), since Google review text cannot be stored |

Unknown inputs score **neutral**, neither rewarded nor penalised. Missing evidence lowers a separate **confidence** rating instead.

| Version | Change |
|---|---|
| v1 | Run of record (2026-11-26) |
| v1.1 | Verification corrections applied (Pizza Garden loyalty, Bubble World platform), Brygid delivery-redirect fingerprint added |
| v1.2 | Bug fix: AI-extracted loyalty findings were being ignored by a key mismatch; random baseline added (excluded from research tiers) |
| v1.3 | Bug fix: brand ownership was matched on the brand's first word, so every "... Pizza" business inherited the Pizza 64 franchise row (8 businesses); 12 unresolved names confirmed from licence records and other non-Google sources. Top 10 and tiers unchanged |

## Top 10

| # | Business | Score | Tier | Why it ranks |
|---|---|---:|---|---|
| 1 | Uncle Fatih's Pizza | 78.4 | High | 12 locations, company-operated, Brygid ordering but no loyalty, email or app ([deep-dive](03_deep_dive_uncle_fatihs.md)) |
| 2 | Big Way Hot Pot | 77.7 | High | Delivery apps + own app; rewards program "under construction"; mobile PageSpeed 49; US expansion |
| 3 | scratch kitchen | 74.7 | High | DoorDash Storefront + phone pickup; newsletter form appears broken; PageSpeed 39 |
| 4 | Bubble World | 72.3 | High | 7 locations; Toast ordering + delivery apps; no loyalty or email |
| 5 | Pizza Factory | 70.6 | High | 9+ locations on Brygid; no loyalty or email; franchise head office |
| 6 | Pizza 64 | 69.6 | Medium | 12+ locations on Brygid; delivery handed to Uber Eats; has loyalty |
| 7 | ZENSHI Sushi | 69.5 | Medium | 14+ locations; ordering not observable from saved pages |
| 8 | Yummy Slice | 69.0 | Medium | 12+ locations on Toast/Square; no loyalty or email |
| 9 | La Meza Grill | 68.5 | Medium | Single location, delivery apps only (site down on re-check) |
| 10 | Pizza Garden | 67.2 | Medium | Has PG Points loyalty; mobile PageSpeed 34 |

**Qualifications a seller should know:**
- **Big Way Hot Pot** is 39% owned by Jiumaojiu International and expanding into the US. It may be bigger and more enterprise than Owner's core customer.
- **ZENSHI** sells franchises (`franchise.zenshisushi.com`), so its decision structure is a head office, not "unknown".
- Several pizza accounts are **franchise systems**: one head-office decision, but the model scores single franchise locations lower.

## How much to trust it

**Evidence checks.** Every AI-extracted quote is checked word for word against the saved page text (`src/extraction/verify.py`): 128 quotes, 0 failures. The 26 "not found" signals for the top 10 were re-checked in a live browser: **22 of 24 held up**, 2 were wrong (both were tools the collector missed, not invented ones), and 2 could not be checked because the site was down. This was a second automated method, not a human review.

**Weight sensitivity.** Moving any category weight ±10 points keeps 10 to 15 of the top 15 in place; 8 businesses stay in the top 15 under every scenario.

**Known weaknesses:**
- **Tiers are compressed:** 69 of 74 scored Medium. The cut-offs were fixed before scoring and kept; any re-cut would be labelled as post-hoc.
- **Location counts are often lower bounds** (from search results, not the brand's own site).
- **Customer experience is not assessed.**
- **No outcome data.** The next step for a real GTM team is to log which prospects convert and re-fit the weights.
- The random baseline ([report](02_vancouver_baseline.md)) scores only about 4 points lower than the research sample. Targeting helps, but the model separates prospects modestly.
