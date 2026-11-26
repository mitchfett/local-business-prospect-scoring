-- Restaurant Prospect Intelligence: SQLite schema
-- Design rules:
--   * Google Places content other than place_id lives ONLY in google_cache (temporary, purged after 30 days).
--   * Every published fact traces to a row in `sources`.
--   * Evidence confidence (signals.evidence_status) is kept separate from opportunity scoring (scores).

PRAGMA foreign_keys = ON;

-- Where every fact came from.
CREATE TABLE IF NOT EXISTS sources (
    source_id      INTEGER PRIMARY KEY,
    url            TEXT NOT NULL,
    source_type    TEXT NOT NULL CHECK (source_type IN (
                       'licence_open_data', 'restaurant_website', 'news', 'social_manual',
                       'google_places', 'pagespeed', 'geocoder', 'vendor_page', 'other')),
    title          TEXT,
    accessed_at    TEXT NOT NULL,              -- ISO timestamp
    usage_note     TEXT,                       -- licence / storage restriction notes
    UNIQUE (url, accessed_at)
);

-- Raw-ish municipal licence rows, normalised to one schema. Open government data: storable and publishable.
CREATE TABLE IF NOT EXISTS licence_records (
    record_id      TEXT PRIMARY KEY,           -- city || ':' || stable key
    city           TEXT NOT NULL,
    licence_id     TEXT,                       -- municipal licence number where one exists
    name           TEXT,                       -- legal / account name
    trade_name     TEXT,                       -- operating name
    address        TEXT,
    postal_code    TEXT,
    status         TEXT,
    issued_date    TEXT,                       -- ISO date, NULL when the source has none
    application_date TEXT,
    category       TEXT,
    naics          TEXT,
    employees      TEXT,
    local_area     TEXT,
    lat            REAL,                       -- from the licence source itself (not Google)
    lon            REAL,
    source_url     TEXT NOT NULL,
    first_seen     TEXT NOT NULL,              -- first date this project saw the row
    last_seen      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_licence_city ON licence_records(city);

-- Brands / restaurant groups.
CREATE TABLE IF NOT EXISTS brand_groups (
    group_id       INTEGER PRIMARY KEY,
    name           TEXT NOT NULL,
    location_count INTEGER,
    size_class     TEXT CHECK (size_class IN ('single', 'small_group', 'regional_group', 'excluded_chain')),
    location_count_source_id INTEGER REFERENCES sources(source_id),
    notes          TEXT
);

-- One row per prospect business (a single restaurant or a group's brand).
CREATE TABLE IF NOT EXISTS businesses (
    business_id    INTEGER PRIMARY KEY,
    name           TEXT NOT NULL,              -- from a non-Google source (website / licence)
    name_source_id INTEGER REFERENCES sources(source_id),
    group_id       INTEGER REFERENCES brand_groups(group_id),
    lane           TEXT NOT NULL CHECK (lane IN ('established', 'new_opening', 'baseline')),
    segment        TEXT CHECK (segment IN ('vancouver', 'metro')),
    municipality   TEXT,
    cuisine        TEXT,
    website        TEXT,
    gate_status    TEXT CHECK (gate_status IN ('pending', 'pass', 'fail')) DEFAULT 'pending',
    gate_reason    TEXT,
    last_researched TEXT,
    created_at     TEXT NOT NULL
);

-- Physical locations of a business.
CREATE TABLE IF NOT EXISTS locations (
    location_id    INTEGER PRIMARY KEY,
    business_id    INTEGER NOT NULL REFERENCES businesses(business_id),
    address        TEXT,                       -- from a non-Google source
    municipality   TEXT,
    lat            REAL,                       -- licence data or BC Address Geocoder only
    lon            REAL,
    coord_source   TEXT,
    licence_record_id TEXT REFERENCES licence_records(record_id),
    place_id       TEXT REFERENCES google_places(place_id)
);

-- Google Place IDs: the only Google content stored indefinitely.
-- discovered_in / discovered_query are this project's own search parameters, not Google content.
CREATE TABLE IF NOT EXISTS google_places (
    place_id       TEXT PRIMARY KEY,
    discovered_in  TEXT,
    discovered_query TEXT,
    first_seen     TEXT NOT NULL,
    screen_status  TEXT CHECK (screen_status IN ('unscreened', 'pass', 'fail', 'review')) DEFAULT 'unscreened',
    screen_reason  TEXT,                       -- this project's decision, e.g. 'closed', 'not_restaurant', 'chain'
    screened_at    TEXT
);

-- Temporary Google content. Purged after 30 days. Never exported or committed.
CREATE TABLE IF NOT EXISTS google_cache (
    place_id       TEXT NOT NULL,
    tier           TEXT NOT NULL CHECK (tier IN ('screen_pro', 'shortlist_enterprise', 'deep_atmosphere')),
    payload_json   TEXT NOT NULL,
    fetched_at     TEXT NOT NULL,
    PRIMARY KEY (place_id, tier)
);

-- Every observed signal, with evidence.
CREATE TABLE IF NOT EXISTS signals (
    signal_id      INTEGER PRIMARY KEY,
    business_id    INTEGER NOT NULL REFERENCES businesses(business_id),
    signal_key     TEXT NOT NULL,              -- e.g. 'direct_ordering', 'delivery_platforms', 'loyalty_program'
    value          TEXT,                       -- e.g. 'present', 'absent', 'doordash;ubereats'
    evidence_status TEXT NOT NULL CHECK (evidence_status IN (
                       'verified', 'partially_verified', 'unconfirmed', 'not_publicly_observable')),
    excerpt        TEXT,                       -- short verbatim excerpt where permitted
    source_id      INTEGER REFERENCES sources(source_id),
    extracted_by   TEXT NOT NULL CHECK (extracted_by IN ('rule', 'ai', 'human')),
    extractor_version TEXT,
    interpretation TEXT,                       -- AI / analyst interpretation, kept apart from the evidence
    verified_by    TEXT,
    verified_at    TEXT,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_signals_business ON signals(business_id, signal_key);

-- Opportunity scores (separate from evidence confidence).
CREATE TABLE IF NOT EXISTS scores (
    business_id    INTEGER NOT NULL REFERENCES businesses(business_id),
    model_version  TEXT NOT NULL,
    digital_gap    REAL,
    account_value  REAL,
    model_fit      REAL,
    cx_signals     REAL,
    total          REAL,
    confidence     TEXT CHECK (confidence IN ('high', 'medium', 'low')),
    tier           TEXT CHECK (tier IN ('high', 'medium', 'low')),
    explanation    TEXT,
    computed_at    TEXT NOT NULL,
    PRIMARY KEY (business_id, model_version)
);

-- The working research sample: which places / licences were selected, for which lane, and why.
-- Holds only IDs and this project's own selection parameters (no Google content).
CREATE TABLE IF NOT EXISTS sample_members (
    member_id      INTEGER PRIMARY KEY,
    lane           TEXT NOT NULL CHECK (lane IN ('established', 'new_opening', 'baseline')),
    member_type    TEXT NOT NULL CHECK (member_type IN ('single', 'group')),
    place_id       TEXT REFERENCES google_places(place_id),
    licence_record_id TEXT REFERENCES licence_records(record_id),
    brand_key      TEXT,
    group_locations_found INTEGER,
    segment        TEXT CHECK (segment IN ('vancouver', 'metro')),
    area           TEXT,
    selection_reason TEXT NOT NULL,
    match_status   TEXT,                       -- new openings: whether a Google place matched the licence address
    business_id    INTEGER REFERENCES businesses(business_id),
    selected_at    TEXT NOT NULL,
    UNIQUE (lane, place_id, licence_record_id)
);

-- Every external API call (Google and others), for cost tracking and auditability.
CREATE TABLE IF NOT EXISTS api_call_log (
    call_id        INTEGER PRIMARY KEY,
    run_id         TEXT NOT NULL,
    api            TEXT NOT NULL,              -- 'places', 'pagespeed', ...
    endpoint       TEXT NOT NULL,
    sku_tier       TEXT,                       -- e.g. 'text_search_ids_only', 'details_pro'
    request_summary TEXT,                      -- never contains the API key
    status_code    INTEGER,
    result_count   INTEGER,
    dry_run        INTEGER NOT NULL DEFAULT 0,
    called_at      TEXT NOT NULL
);
