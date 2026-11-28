# Restaurant Prospect Intelligence: Metro Vancouver

An AI-assisted research pipeline that finds independent restaurants and small restaurant groups in Metro Vancouver, reads their public websites for evidence of how they sell online, and ranks them as prospects for an integrated restaurant platform. The worked example is **Owner.com**.

> This is an exploratory prioritisation model. It ranks prospects on observable evidence; it does not predict conversion.

## Results

| Report | What it answers |
|---|---|
| [01 Prospect ranking](reports/01_prospect_ranking.md) | Which of 78 researched businesses look like the strongest Owner prospects, and how far to trust the ranking |
| [02 Vancouver baseline](reports/02_vancouver_baseline.md) | What a *random* Vancouver restaurant looks like online, from 100 licences drawn from 3,015 |
| [03 Deep-dive: Uncle Fatih's Pizza](reports/03_deep_dive_uncle_fatihs.md) | The #1 prospect: an Owner vs Brygid displacement case, with pitch and discovery questions |

**Headline findings**

- **About one in three in-scope Vancouver restaurants (23 of 74) has no real website**: only social, delivery-app or directory pages, a placeholder, or an ordering page standing in for one. Each "no website" was confirmed with a live search, because Google Places alone missed 9 of 23 sites.
- **No ordering platform dominates.** 24 random restaurants with online ordering use 16 different platforms. The competition is fragmentation and doing nothing.
- **Basic restaurant SEO is mostly undone.** Only 30 of 74 (41%) have their own site with a menu Google can read as text, and 3 in 4 readable sites have no structured restaurant data.
- **Loyalty programs are almost absent** (4% of checkable sites), and only 25% capture email.
- **Zero Owner customers** were found in about 110 readable sites.
- The top prospect, Uncle Fatih's (12 locations), already has ordering through **Brygid, a Vancouver vendor**. The opening is retention (loyalty, email, app), not ordering.

## How it works

![Eight-step pipeline: find, screen, sample, find website, collect, extract, verify, score](docs/pipeline.svg)

```
Discovery ─► Screening ─► Sampling ─► Website lookup ─► Polite collection ─► Extraction ─► Verification ─► Scoring
Google Places   chains,     seeded,     Places Details     robots.txt,          rule-based      excerpt check,   config-driven,
 + 9 city       closed,     stratified, (licence address   rate-limited,        fingerprints    live browser     neutral unknowns,
 licence feeds  non-food    + random    matching)          saved locally        + AI review     re-check         confidence rating
```

| Stage | Code | Notes |
|---|---|---|
| Licence feeds (9 cities) | `src/licences/` | Open government data; contact fields never collected |
| Discovery & screening | `src/discovery/` | Google Places Text Search (free IDs-only tier) + Details; hard per-run call caps |
| Sampling | `src/collection/sample.py`, `baseline.py` | Fixed seeds; every inclusion and exclusion recorded with a reason |
| Website lookup | `src/collection/lookup.py` | Google `websiteUri` used only to reach the restaurant's own site |
| Collection | `src/collection/websites.py`, `order_links.py`, `pagespeed.py` | Respects robots.txt; follows Order buttons to identify platforms |
| Extraction | `config/fingerprints.yaml`, `src/extraction/` | Technology fingerprints + AI-assisted reading of page digests |
| Verification | `src/extraction/verify.py`, `data/manual/` | Every AI quote must appear verbatim in saved pages; analyst verdicts applied on rebuild |
| Scoring | `config/scoring.yaml`, `src/scoring/` | Weights fixed and committed before scoring; ±10-point weight sensitivity test |

## Evidence rules

1. **Every signal carries an evidence status**: verified, partially verified, unconfirmed (looked for, not found) or not publicly observable.
2. **"Not found" is not "absent."** Unknowns score neutral; missing evidence lowers confidence instead.
3. **AI output is checked, not trusted.** An extracted quote that is not in the saved page text is rejected (128 checked, 0 failed).
4. **The model was fixed before scoring.** Later versions changed the data (verification corrections, bug fixes), never the weights.
5. **Samples are not redrawn after looking.** Out-of-scope picks are flagged and kept.

## Data handling

- **Google Places content** is cached only temporarily and purged after 30 days (`python -m src.common.retention`). It is never committed or published.
- **Raw website HTML** stays local (`data/raw/`, git-ignored).
- **Licence data** is open government data. Business names can be a sole proprietor's personal name, so the row-level processed files are not published; only aggregate outputs are.
- Contact details (phone, email) are not collected from licences.

## Run it

```
pip install -r requirements.txt
# .env: GOOGLE_API_KEY=... (restricted to Places API (New) + PageSpeed Insights)
python -m src.licences.run                     # licence snapshots
python -m src.discovery.discover               # Google discovery (call-capped)
python -m src.discovery.screen
python -m src.collection.sample                # research sample
python -m src.collection.baseline              # random baseline
python -m src.collection.lookup
python -m src.collection.websites
python -m src.collection.order_links
python -m src.collection.pagespeed
python -m src.collection.pagespeed --category seo   # Lighthouse SEO (descriptive, not scored)
python -m src.extraction.seo                   # restaurant SEO checks on saved pages (descriptive, not scored)
python -m src.extraction.digest                # then AI review -> data/raw/extraction/ai_review_v1.json
python -m src.extraction.verify data/raw/extraction/ai_review_v1.json
python -m src.scoring.build
python -m src.scoring.score --version v1.2
python -m pytest
```

## Adapting it to another market

The pipeline is config-driven. Most of it carries over to any local-business GTM question. See [docs/adapting.md](docs/adapting.md).

## Sources

See [docs/source_register.md](docs/source_register.md) for every external source, how it was used, and its limits.
