# Adapting the pipeline to another market or product

Most of this project is not specific to restaurants or to Owner.com. A GTM team selling to any kind of local business (salons, clinics, gyms, trades, retail) can reuse it by changing configuration rather than code.

## What carries over unchanged

| Component | Why it is generic |
|---|---|
| Licence ingestion (`src/licences/`, `config/licence_sources.yaml`) | City open-data portals publish licences for every business type. Change the filter (`where:`) per city. |
| Google discovery and screening (`src/discovery/`, `config/discovery.yaml`) | Edit `queries` and `areas`. Call caps and the free IDs-only search tier work the same. |
| Sampling (`sample.py`, `baseline.py`) | Seeded, stratified, with recorded reasons. The random baseline is the most reusable idea: always benchmark a targeted list against the population. |
| Polite collection (`websites.py`) | robots.txt, rate limits, saved HTML. Adjust `SUBPAGE_HINT` to the pages that matter in your vertical. |
| Technology fingerprints (`config/fingerprints.yaml`) | Add any vendor you want to detect (booking tools, POS, e-commerce, chat widgets, analytics) as URL patterns. |
| Verification (`verify.py`, `data/manual/verification_results.csv`) | Excerpt checking and verdict loading are signal-agnostic. |
| Evidence statuses and neutral unknowns | A general rule for any evidence-based scoring. |

## What you would change

1. **Signals.** Decide which observable facts indicate need for your product, and add a fingerprint or keyword rule for each. For a salon booking tool these might be: online booking present (which vendor), Instagram-only presence, gift cards, memberships.
2. **Scoring config.** Write a new `config/scoring.yaml` (categories, weights, sub-score rules, tiers) and **commit it before scoring**.
3. **Scoring functions.** `src/scoring/score.py` maps signals to sub-scores. The restaurant-specific parts (`ordering_gap`, `retention_gap`, `takeout`) would be replaced by your own.
4. **Scope rules.** `config/chains.yaml` and the non-restaurant patterns in `src/licences/new_openings.py` define what is out of scope.
5. **AI extraction prompt.** The digest keeps only lines matching `RELEVANT` in `src/extraction/digest.py`; change it to your signals.

## Constraints that come with it

- **Google Maps Platform terms:** Places content may only be cached temporarily and cannot be redistributed. Each user needs their own API key, with its own costs and quotas.
- **Privacy:** licence data can include individuals' names. Keep row-level outputs private and publish aggregates.
- **Website collection:** respect robots.txt and blocks (`http_403` is recorded, not worked around).
- **Validation:** none of this proves who will buy. Log outcomes (meetings, wins, losses) against the scores and re-fit the weights once there is enough data.

## Ideas for further signals

- Places API attributes (takeout, delivery, reservable) and opening hours.
- Review volume and recency as a demand proxy (counts and dates, not stored review text).
- PageSpeed Core Web Vitals beyond the single performance score.
- Restaurant SEO checks (`src/extraction/seo.py`) adapt to any vertical by changing the schema.org types (e.g. `HealthAndBeautyBusiness`, `Dentist`) and the menu rule (e.g. a services or price list).
- Weekly licence snapshots to catch openings, ownership changes and closures as they happen.
