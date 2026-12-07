# Restaurant Prospect Intelligence: Metro Vancouver

Two connected pieces of work, using **Owner.com** as the worked example:

1. **The research** (Project 1): an AI-assisted pipeline that finds independent restaurants in Metro Vancouver, reads their websites for evidence of how they sell online, and ranks them as prospects. It also measures a random baseline of 100 licences, so the findings describe the market, not just a hand-picked list.
2. **The tool** (Project 2): a live app a sales rep can use on any restaurant. It reuses the research pipeline's rules and scoring model unchanged, and it was tested against the research pipeline's reviewed labels.

Follow-up, **Project 3: [Restaurant Guest Retention](https://github.com/mitchfett/restaurant-guest-retention)**: the retention gap this research points to, measured from the inside with a real pizzeria's Toast POS data (SQL; published as percentages only).

> The scoring is an exploratory prioritisation model. It ranks prospects on observable evidence; it does not predict conversion.

## The tool: restaurant account research

![Demo: pick a restaurant, get its ordering setup, score, a quoted rep brief and a first-touch email](docs/demo.gif)

![How the tool works: it reuses Project 1's fingerprint rules, scoring model and reviewed labels; a lookup reads the site, finds signals, scores, has Claude write a brief, and checks every quote](docs/live_tool.svg)

Paste any restaurant's website and in about 5–30 seconds you get:

1. **What it uses to sell online**: ordering platform (found by following its Order buttons), delivery apps, loyalty, email sign-up, app, location count, menu format and search basics. Each finding links to the page it came from and quotes the text.
2. **An opportunity score** from the same model as the ranking below, unchanged.
3. **A rep brief and first-touch email** written by Claude. Every fact must quote the page, and the code checks each quote word for word before showing it.

**Live app:** https://local-business-prospect-scoring-d88htdrk3nhakghmcldytm.streamlit.app/ (some restaurant sites don't answer requests from cloud servers; the app says so after 45 seconds rather than hanging)

```
streamlit run app/streamlit_app.py        # rep brief needs ANTHROPIC_API_KEY
python -m src.live.analyze https://www.unclefatih.com     # same checks from the command line
```

**How well it works** (`python -m src.live.evaluate --signals`, 103 restaurants from the Project 1 sample, re-read live on 2026-11-28):

| Signal | Agrees with Project 1's reviewed labels |
|---|---:|
| Ordering setup (direct / delivery apps only / none) | 56 / 59 (95%) |
| Ordering platform | 44 / 51 (86%) |
| Delivery-app links | 103 / 103 |
| Loyalty program | 88 / 89 |
| Email sign-up | 87 / 90 |
| Location count, where Project 1 verified one | 7 / 13 found, all 7 exact |

On the 22 facts that were re-checked by hand in a live browser, the tool got **18 right, 0 wrong, and returned "unknown" for 4** (two sites whose homepages are drawn by JavaScript; it says so rather than guessing). The tool shares its rules with Project 1, so the agreement table mainly shows the rules reproduce on live sites; the hand-checked facts are the accuracy test.

**Rep briefs** (`python -m src.live.evaluate --briefs 20`, 20 named restaurants, 2026-11-28, about 5 cents each):

| Check | Result |
|---|---:|
| Key facts whose quote was found word for word on the site (checked by code) | 108 / 110 |
| Location count correct, where Project 1 verified one | 2 / 2 |
| Emails stating a missing feature as fact ("you don't have…") | 0 / 20 |
| Verified facts that say more than their quote* | 7 / 108 |
| Emails making claims about Owner beyond its listed products* | 2 / 20 |

\*Read by Claude, the coding assistant, not by a human reviewer. A real quote does not guarantee the point built on it adds nothing. For example, one brief named the founders when the quote didn't. So the app shows each quote next to its point, and the rep can see exactly what the site said. Full summary: `data/processed/eval_live_briefs.json`.

## The analyzer API

The same analysis and score, as an HTTP endpoint for Clay columns, CRM sync jobs and other tools (`api/main.py`; Project 4 plan in [docs/p4_scope.md](docs/p4_scope.md)).

```
POST /analyze   {"url": "https://meneds.ca/"}   header X-API-Key
-> {"status": "ok", "summary": {"fit_score": 65.6, "tier": "medium", "ordering_platform": "bigholler",
    "loyalty": "not_found", "email_signup": "not_found", "locations_stated": 5, ...}, "signals": {...}, "score": {...}}
```

- Site problems (robots.txt says no, timeout, social page) return 200 with a `status`, so a batch job records them instead of failing.
- Signals stay three-valued (`found` / `not_found` / `unknown`), never collapsed to true/false.
- Every fetch, including each redirect, must go to a public address (`src/common/netguard.py`), so the endpoint can't be used to reach the host's private network.
- API key, a per-key rate limit and a cap on concurrent analyses.

Run locally: `ANALYZER_API_KEY=... uvicorn api.main:app`. Deployed on Railway with `railway.toml`.

The same analysis feeds HubSpot (`src/gtm/`): a weekly job turns new restaurant licences (nine Metro Vancouver cities plus Calgary, Edmonton and Toronto) into HubSpot companies (website found and checked, analysed, scored), and an hourly job analyses any company someone gives a website in HubSpot. Re-runs never duplicate a company: each carries a unique sync key.

**HubSpot and Salesforce.** The pipeline writes through one CRM interface (`src/gtm/crm.py`), so the same run can land restaurants as HubSpot companies, Salesforce Leads, or both (`CRMS=hubspot,salesforce`). Each restaurant is analysed once and each brief written once, whichever CRMs receive it. The Salesforce side is defined in config like HubSpot's (`config/salesforce.yaml`): custom Lead fields with External IDs for upserts, a permission set for field access, and login through an External Client App using the OAuth client credentials flow.

## Account briefs

A one-page pre-call brief for a rep, written by Claude from collected facts only (`src/brief/`). Each industry is a pack: a config file (`config/briefs/<pack>.yaml`: who reads it, what is sold, what "stage" means, what to look for) and a small collector. The engine and the brief's sections stay the same.

- **Restaurant pack** (weekly, on every scored licence company): licence record, the analyzer's evidence, homepage cues ("opening soon", "now hiring"), job posts and press found by web search. Delivered as a note on the CRM record (HubSpot timeline note or Salesforce Note), with a short version in a field.
- **B2B SaaS pack** (on demand: `python -m src.brief saas <domain>`): homepage, tools the site loads, the public Greenhouse / Lever / Ashby job board (open roles by team, recent posts, GTM and RevOps roles, tools named in job descriptions) and news.

Every claim cites its sources, and the response schema only accepts ids of facts that were actually collected. "Not found" and "couldn't check" stay separate, gaps go under "don't assume", web text is treated as data, and private individuals aren't described. A brief is rewritten only when its facts change.

## Research results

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
- The top prospect, Uncle Fatih's (12 locations), already has ordering through **Brygid, a Vancouver vendor**. The opening is retention (loyalty, email, app), not ordering. [Project 3](https://github.com/mitchfett/restaurant-guest-retention) measures that gap in a real restaurant's POS data.

## How the research pipeline works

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
python -m src.scoring.score --version v1.3
python -m src.gtm.pipeline --dry-run          # weekly licence -> HubSpot job (see src/gtm/pipeline.py)
python -m src.gtm.pipeline --days 90 --dry-run   # look back 90 days instead of 45 (or set LOOKBACK_DAYS, 1-365)
python -m src.brief saas example.com           # account brief for any B2B company
python -m src.gtm.salesforce --setup           # create the Salesforce Lead fields + permission set (safe to re-run)
python -m src.gtm.crm copy hubspot salesforce  # bring existing pipeline records into Salesforce
python -m pytest
```

## Adapting it to another market

The pipeline is config-driven. Most of it carries over to any local-business GTM question. See [docs/adapting.md](docs/adapting.md).

## Sources

See [docs/source_register.md](docs/source_register.md) for every external source, how it was used, and its limits.
