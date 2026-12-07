# Project 4 scope: from prospect research to a working CRM pipeline

*Draft, 2026-12-03. Not built yet.*

## The goal

Projects 1 and 2 find and research restaurants, but the results end in a CSV and a web page. Project 4 turns them into a running revenue system:

**new licence → qualify → research the website → score → HubSpot record a rep can act on → weekly rescore → outcomes logged → score checked against outcomes.**

What this needs to show a GTM engineering hiring manager:
- a CRM as the system of record
- integrations that are safe to re-run
- scheduled jobs in production
- a feedback loop from outcomes back to the model

## What already exists (reused, not rebuilt)

| Need | Existing code |
|---|---|
| Discovery from new licences | `src/licences/` (9 feeds) + `src/licences/new_openings.py` (dated rules for 5 cities) |
| Chain screening | `src/discovery/screen.py`, `config/chains.yaml` |
| Website research → signals | `src/live/analyze.py` (fingerprints for 29 platforms, evidence for every signal) |
| Score | `src/live/score.py` → the committed model `config/scoring.yaml` |
| Rep brief | `src/live/brief.py` (Claude, with every quote checked in code) |
| Polite HTTP | `src/common/http.py` |

## Architecture

```
Railway (Python service, this repo)
 ├─ weekly cron: licence feeds → new openings → screen → find domain → analyze → score → HubSpot upsert
 ├─ weekly cron: rescore companies already in HubSpot → if a signal changed, create a task for the rep
 ├─ hourly: companies a person gave a website (status needs_website, domain now set) → analyze
 └─ POST /analyze  (API-key auth)  ← Clay HTTP column during the trial; anyone else's tool after
HubSpot (free CRM, service key) = system of record
 └─ companies with custom properties: fit score, tier, confidence, ordering platform, loyalty / email / app found,
    evidence URLs, licence id and date, model version, last analyzed; account brief as a note on every scored company
Outcomes: outcome property on the company → weekly export → SQL: does the score predict replies and meetings?
```

**Not in P4:** n8n. It fits better in Project 5 (waits, branching, inbound webhooks). Using one orchestrator per project keeps each one explainable.

## Constraints that shape the design

1. **Clay's HTTP API column, webhooks and HubSpot sync need the Growth plan** (about US$495/mo per third-party pricing reviews; check clay.com/pricing). The 14-day trial reportedly includes them. So the pipeline must work without Clay, with Clay as a time-boxed demo: Clay table → `/analyze` → find the decision-maker → HubSpot. Start the trial only once phases 1–3 work.
2. **Google Places data can't live in the CRM.** P1's rule: Google content is cached for at most 30 days and never published or stored long-term. A HubSpot record is long-term storage. So company identity comes from licence data, and the website domain must come from a non-Google source. **This is the open design question; see below.**
3. **Private data.** Licence "name" fields are sometimes a person's name. CRM contacts hold personal details. Both stay in a private HubSpot account; screenshots and the repo show company-level data only.
4. **HubSpot limits** (developers.hubspot.com usage guidelines): 100 requests per 10 seconds and 250k per day on Free/Starter. A weekly run is far under that. Companies allow 1,000 custom properties (checked via the limits API); the sync uses 10.
5. **HubSpot auth is a service key.** HubSpot no longer lets new accounts create private apps. Service keys can't receive webhooks, so "a person adds a website in HubSpot" is picked up by an hourly poll, not a webhook. Simpler, and no public callback endpoint.

## Phases

| # | Phase | Done when | Est. |
|---|---|---|---|
| 0 | Accounts | HubSpot free CRM with a private-app token in `.env`; Railway account; decisions below made | you, ~1 hr |
| 1 | Analyzer API | **Done 2026-12-03.** `POST /analyze` returns signals + score + evidence; API key; rate limit; tests; runs locally | 1 day |
| 2 | HubSpot sync | **Done 2026-12-03.** `src/gtm/`: property setup safe to re-run, unique `ra_sync_key` read directly (search index lags writes by seconds; the first live run made a duplicate this way, now a regression test), hand-made companies adopted, only changed fields sent, dry run, `sync_log` | 2 days |
| 3 | Scheduled pipeline | **Done 2026-12-03**; Railway schedules set in each service's Settings (config-as-code is deprecated). `src/gtm/pipeline.py`: live licence feeds for the 5 dated cities into an in-memory DB, new-opening rules, chain screen, website guessed from the trade name and accepted only if the page shows the name and the city or street, then analysed and synced; otherwise a `needs_website` record with the domains tried. `--queue` analyses companies given a website in HubSpot. First live run: 66 candidates, 15 processed, **3 of 15 had a confirmable website**. The misses checked by hand were real (placeholder pages, a chain's head-office site, a fashion brand), so most brand-new restaurants have no website yet. **Website finder, 2026-12-03:** the real cause of the low hit rate was a shared 35-second fetch budget across the run (fixed: one per licence). Added Brave search, with Claude judging only unclear results (high confidence only), and a 28-day re-search of `needs_website` records. Licence records scored: **5 of 51 → 21 of 51** (9 by guess, 2 by search, 5 by search + Claude); no wrong-business matches on a hand check. | 2 days |
| 4 | Account briefs + rescore | **Briefs done 2026-12-04** (`src/brief/`): an engine plus swappable ICP packs (`config/briefs/`). Facts are collected with sources; Claude writes a one-page pre-call brief from them only, citations limited by schema to real fact ids; delivered as a HubSpot note plus `ra_brief_summary`; rewritten only when the facts change. Restaurant pack runs in the weekly job (21 briefs written); B2B SaaS pack reads public Greenhouse/Lever/Ashby job boards on demand. Licence date now stored. **Still to do:** weekly rescore with a task when a signal changes, and passive outcome tracking (did the site add online ordering, loyalty or email capture). | 1–2 days |
| 5 | Clay demo (trial) | Clay table calling `/analyze`, then decision-maker lookup, pushed to HubSpot; 90-second GIF | 1 day inside the trial |
| 5b | Salesforce sync | Same companies and briefs in a free Salesforce Developer Edition org: most GTM engineering roles ask for Salesforce | 1–2 days |

**Phase 5b progress (2026-12-06):** Developer Edition org connected (External Client App, client credentials flow). 14 custom Lead fields and a "Restaurant Pipeline" permission set created from `config/salesforce.yaml`; fields added to the Lead page layout. Shared CRM interface (`src/gtm/crm.py`): pipeline, queue, recheck and briefs write to HubSpot, Salesforce or both (`CRMS`), analysing and briefing each restaurant once. 55 HubSpot records copied in as Leads; briefs land as Notes (classic Notes until enhanced Notes is switched on). **2026-12-07:** Lead assignment rule "Restaurant routing" (high tier → High-Fit Restaurants queue, medium → owner) applied on create only (`Sforce-Auto-Assign`), so refreshes never re-route. Record-triggered Flow "Lead signal change task" creates a Task with before → after values when tier, ordering or retention tools change; definition kept in `salesforce/flows/`. Dashboard "Restaurant Pipeline" (tier mix, city × tier, high-fit queue, open follow-up Tasks) on four reports. Hourly queue now skips CRM vendors' sample records (HubSpot's own "HubSpot" company had been analysed and copied; deleted from both CRMs). Still to do: turn Salesforce on in Railway (SF_* variables + CRMS).

**More cities (2026-12-07):** candidates now alternate between cities (Vancouver's backlog had filled every 40-licence run, so the other four BC cities were never reached). Added the four undated Metro Vancouver cities via a committed hashed baseline, and Calgary, Edmonton and Toronto via their open-data feeds: about 260 new-restaurant candidates per 45 days on top of Metro Vancouver's ~60.
| 6 | Outcome loop + write-up | Revised 2026-12-04: GTM engineers build the system rather than run outreach, so the outcome is observed, not sent: does a high score predict a restaurant adding online ordering, loyalty or email within 90 days? Reply outcomes only if Cogsr outreach to the same ICP runs. Write-up goes on the portfolio site. | 1–2 days |

Total: roughly 8–10 working days.

## Decisions needed

1. **Where does the website domain come from without Google?** Options:
   - (a) a web-search API (Brave or Bing; check terms and free tier)
   - (b) guess from the trade name and confirm the site exists and its title matches
   - (c) Clay's domain finder, during the trial only
   - (d) leave it blank and have a person add it in HubSpot, which triggers analysis

   Recommendation: (b) plus (d) first, since they're free and explainable; add (a) if the hit rate is low.

   **Decided 2026-12-03:** (b) + (a) Brave search + Claude for unclear cases, + (d). Google Custom Search is closed to new customers, and Places website data can't be stored.
2. **Who are the outcomes for?** The feedback loop needs real outreach. Options:
   - Cogsr (your food-cost startup): honest and real, but it means a second scoring profile.
   - Owner-style outreach only as a demo: no real outcomes, and the loop becomes a template.

   Recommendation: decide before phase 6. Without real outcomes, the README must say the loop is built but not yet validated.

   **Decided 2026-12-04:** passive outcome (adoption of ordering/loyalty/email seen on the site); Cogsr outreach reply data only if it happens anyway. Phase 5b (Salesforce) comes before the Clay trial.
3. ~~Repo~~ Decided: this repo, `src/gtm/` + `api/`.
4. ~~HubSpot account type~~ Decided: standard free CRM account with a service key.

## Risks

- New-licence volume may be small. That's fine for a demo, and the README reports the real counts.
- A domain guess could match the wrong company. To prevent that, a match needs both the name and the city on the page, and unmatched rows go to a review queue, not to HubSpot.
- Railway pricing: check the current plan; a weekly cron plus a small API should be low cost.
