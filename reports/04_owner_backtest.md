# Does the fit score pick the restaurants that actually bought Owner?

*A backtest against 231 real Owner.com customers, using archived versions of their websites from before they switched. Data collected 2026-12-09/10. Scoring model v1 (unchanged) and a v2 candidate tested out of time.*

## The question

The prospect score (reports 01–03) was built from a hypothesis about who needs a direct-ordering platform: restaurants that rely on delivery apps or have no online ordering score highest, and those already on Toast, Square or Clover score lower because switching is hard. Those weights were committed before any scoring, but they had never been checked against real buyers.

This backtest checks them: **when real Owner customers' websites are scored as they looked just before the switch, do they score higher than similar restaurants nearby that did not switch?**

## Results

1. **v1 barely separates buyers from non-buyers.** AUC is **0.55** (95% interval 0.51–0.59), where 0.5 is a coin flip. It is 0.63 when restricted to sites with enough page content to read.
2. **The ordering hypothesis was backwards.** Owner customers were *more* likely than their neighbours to already have direct online ordering (59% vs 45%), and less likely to have none (29% vs 40%). ChowNow alone ran on 10% of customers' sites and 1% of controls'. **Owner wins competitors' existing customers more than restaurants with no online ordering at all.**
3. **A re-ranked v2 does somewhat better on customers it was not tuned on.** Values were set using early switchers only. On the 156 later switchers, AUC rises from 0.53 to **0.56**, and the share of customers in the score's top band rises from 1.10× to **1.33×** the controls' share. v2 beat v1 in 93% of bootstrap resamples. The 95% interval for the improvement (−0.01 to +0.06) still includes zero, so it is not yet proven.

## Method

**Who the customers are.** Owner builds each customer a branded app and publishes it under the restaurant's name with an Apple bundle id starting `com.owner.` Searching the public App Store API for cuisine words found **1,909** such apps. From a random sample of 600, the app's Support link led to the restaurant's own site, and **567** were confirmed as Owner sites by Owner's code on the live homepage (`static-content.owner.com`, `*.app.ordersave.com`). Restaurants without a branded app are not covered, which is a limitation.

**When they switched, and what they looked like before.** For each site, the Wayback Machine's capture index was binary-searched for the first capture that carries Owner's code. The last capture before it was scored with **the same analyzer and the same scoring model as the live tool, unchanged**. A guard refuses any archived page dated after the switch, so the score never sees Owner's own work. A capture had to be within 365 days of the switch to count.

| Step | Count |
|---|---:|
| Owner-built apps found on the App Store | 1,909 |
| Random sample with a verified Owner website | 567 |
| Archived before the switch, within 365 days, and readable | 247 |
| With at least one matched comparison restaurant | **231** |

Most of the losses are archive coverage. 94 sites were never archived, 61 were already on Owner in their first capture, and in 118 the archive had not yet captured the switch (the latest readable capture predates Owner). The rest were captures more than a year before the switch, or pages that would not load.

**Who they are compared with.** For each customer, up to three nearby independent restaurants that did *not* move to Owner were picked: from OpenStreetMap, within 5 km, with a website and no chain tag. Each was scored as its site was archived within ±120 days of *that customer's* switch date. A candidate on Owner then or now was excluded. This gives **661** controls matched on place and time, so local market and the web of that year are held constant.

**What this can and cannot say.** This is a case-control design. It shows which profiles are over- or under-represented among buyers (lift), **not a conversion rate**. Owner's own targeting shapes who becomes a customer, so the results describe "who Owner wins" as much as "who needs Owner". Customers are mostly US. The Vancouver research data was not used here.

## 1. v1 barely separates buyers from neighbours

| | Customers | Controls | AUC (95% interval) |
|---|---:|---:|---|
| All matched groups | 231 | 661 | **0.55** (0.51–0.59) |
| Customer page ≥ 3,000 characters | 191 | 544 | **0.63** (0.59–0.67) |

Thin archived pages (a single splash page, an image menu) give the analyzer little to read, so those customers score near neutral. On substantial pages the signal is real but modest.

Lift by v1 score band (all groups):

| Fit score | Customers | Controls | Lift |
|---|---:|---:|---:|
| 50–54 | 22% | 22% | 1.02 |
| 55–57 | 17% | 23% | 0.72 |
| 58–60 | 25% | 32% | 0.76 |
| **61–64** | **35%** | **16%** | **2.14** |
| 65+ | 1% | 5% | 0.25 |

The 61–64 band is strongly over-represented. The 65+ band, which v1 treats as its best prospects, is under-represented. In v1 the top scores go to restaurants with no direct ordering, and that is the profile Owner wins *least*.

## 2. Owner customers already had online ordering

| Ordering setup before the switch | Customers | Controls | Lift |
|---|---:|---:|---:|
| Standalone ordering tool (ChowNow, DoorDash Storefront, etc.) | 34% | 25% | 1.36 |
| Standalone tool **plus** delivery-app links | 7% | 3% | 2.4 |
| POS-native ordering (Toast, Square, Clover) | 14% | 15% | 0.91 |
| POS-native **plus** delivery-app links | 4% | 2% | 1.8 |
| No online ordering found | 29% | 40% | **0.73** |
| Delivery apps only | 2% | 1% | — (12 restaurants in total) |
| Unclear | 10% | 13% | 0.76 |

| Platform on the site before the switch | Customers | Controls |
|---|---:|---:|
| ChowNow | **10%** | **1%** |
| Clover | 4% | 1% |
| Toast | 12% | 14% |
| DoorDash Storefront | 9% | 8% |
| Square | 2% | 3% |

The clearest signal in the data is ChowNow: one in ten customers was running it, against one in a hundred neighbours. Toast users switch at about their share of the market. So the "POS-native is a hard switch" penalty is not supported either way, but the "no ordering = biggest opportunity" premium is contradicted.

## 3. A v2 candidate, tested out of time

To avoid tuning on the same data used for judging, customers were split by switch date:

- **Train:** first Owner capture before 2025-07-01. 75 customers, 218 controls.
- **Test:** on or after that date. 156 customers, 443 controls. Not looked at while choosing v2.

The direction of the ordering pattern was the same in both halves. Standalone tools were over-represented (train 1.5×, test 1.3×) and "none found" was under-represented (0.66×, 0.77×).

The v2 candidate (`config/scoring_v2_candidate.yaml`) changes **only the ordering values** and leaves every other weight as in v1. It now ranks a switchable standalone ordering tool highest (1.0 with delivery apps, 0.85 without) and drops "no ordering found" from 0.7 to 0.4.

| Test set (later switchers) | AUC | Customers at/above controls' 75th pct | Controls there | Lift |
|---|---:|---:|---:|---:|
| v1 | 0.53 | 47% | 42% | 1.10× |
| **v2** | **0.56** | 39% | 29% | **1.33×** |
| v1, pages ≥ 3,000 chars | 0.61 | 55% | 42% | 1.32× |
| **v2, pages ≥ 3,000 chars** | **0.64** | 45% | 28% | **1.60×** |

Paired bootstrap of the AUC gain on the test set: **+0.03**, 95% interval −0.008 to +0.062 (−0.008 to +0.076 on substantial pages). v2 was better in 93–94% of resamples. *(Scores tie heavily, so the controls' 75th percentile holds more than 25% of controls.)*

**Reading:** v2 is a consistent but small improvement that is not yet statistically settled. The bigger lesson is in what it changes. The ordering signal should count as **displacement opportunity** (a competitor's tool that Owner can replace), not as a **gap**.

## What this changes for prospecting

- **Target competitive displacement.** Restaurants on ChowNow and similar standalone ordering tools are the most over-represented profile among real buyers. That is a list sales can build directly from the platform fingerprint the live tool already detects.
- **Don't treat "no online ordering" as the top tier.** Those restaurants may need Owner, but they are the profile Owner converts least often.
- **The score's other inputs carry little information in archived data.** Location count, ownership and reviews mostly score neutral on old captures, so this backtest tests the website-readable part of the model only.

## Next steps

1. Score the remaining ~1,300 discovered customers to grow the test set. The pipeline is resumable. The main limit is Wayback rate limits.
2. Add a pre-switch platform feature (e.g. "on ChowNow") directly, and test it on customers discovered after this report.
3. Adopt v2 in the live tool only if the gain holds on that new data.

---

*Reproduce: `python -m src.backtest.report [--min-chars 3000]` and `python -m src.backtest.reweight [--min-chars 3000]`. Row-level data (`data/backtest/`) stays local; this report publishes aggregates only.*
