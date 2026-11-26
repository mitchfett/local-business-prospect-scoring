"""Google Places pipeline tests. All offline: responses come from tests/fixtures/places (simulated)."""
from datetime import datetime, timedelta, timezone

import pytest

from src.common.config import ROOT, load_yaml
from src.common.db import connect
from src.common.retention import purge
from src.discovery.discover import discover
from src.discovery.places_client import CallBudgetExceeded, PlacesClient
from src.discovery.screen import chain_match, screen

FIX = ROOT / "tests" / "fixtures" / "places"
SETTINGS = load_yaml("discovery")
CHAINS = load_yaml("chains")["chains"]
TYPES = set(SETTINGS["screening"]["restaurant_types"])
AREA = {"vancouver": SETTINGS["areas"]["vancouver"]}


@pytest.fixture
def conn():
    return connect(":memory:")


def test_discovery_dedupes_place_ids_across_pages(conn):
    client = PlacesClient(conn, fixtures_dir=FIX, settings=SETTINGS)
    stats = discover(client, conn, AREA, ["pizza restaurant"], max_pages=3)
    assert stats["calls"] == 2                       # page 2 has no nextPageToken
    assert stats["ids_seen"] == 5 and stats["new_ids"] == 4
    assert conn.execute("SELECT COUNT(*) FROM google_places").fetchone()[0] == 4


def test_call_cap_is_enforced(conn):
    caps = dict(SETTINGS["call_caps"], text_search_ids_only=1)
    client = PlacesClient(conn, fixtures_dir=FIX, settings=SETTINGS, caps=caps)
    with pytest.raises(CallBudgetExceeded):
        discover(client, conn, AREA, ["pizza restaurant"], max_pages=3)


def test_every_call_is_logged_without_the_key(conn):
    client = PlacesClient(conn, fixtures_dir=FIX, settings=SETTINGS)
    discover(client, conn, AREA, ["pizza restaurant"], max_pages=3)
    rows = conn.execute("SELECT sku_tier, dry_run, request_summary FROM api_call_log").fetchall()
    assert len(rows) == 2 and all(r["sku_tier"] == "text_search_ids_only" and r["dry_run"] == 1 for r in rows)
    assert not any("AIza" in r["request_summary"] for r in rows)


def test_screening_decisions(conn):
    client = PlacesClient(conn, fixtures_dir=FIX, settings=SETTINGS)
    discover(client, conn, AREA, ["pizza restaurant"], max_pages=3)
    screen(client, conn, None, TYPES, CHAINS)
    got = {r["place_id"]: (r["screen_status"], r["screen_reason"]) for r in
           conn.execute("SELECT place_id, screen_status, screen_reason FROM google_places")}
    assert got["FAKE_OPEN_1"] == ("pass", "")
    assert got["FAKE_CLOSED_2"] == ("fail", "status:closed_permanently")
    assert got["FAKE_CHAIN_3"] == ("fail", "chain:pizza hut")
    assert got["FAKE_NOTREST_4"][1].startswith("not_restaurant")


def test_chain_match_uses_whole_words():
    assert chain_match("Subway Kingsway", CHAINS) == "subway"
    assert chain_match("McDonald's", CHAINS) is not None
    assert chain_match("Subwayside Noodles", CHAINS) is None
    assert chain_match("Joe's Diner", CHAINS) is None


def test_retention_purges_old_google_content_but_keeps_place_ids(conn):
    old = (datetime.now(timezone.utc) - timedelta(days=31)).isoformat()
    new = datetime.now(timezone.utc).isoformat()
    conn.execute("INSERT INTO google_places (place_id, first_seen) VALUES ('P1', ?)", (old,))
    conn.execute("INSERT INTO google_cache VALUES ('P1','screen_pro','{}',?)", (old,))
    conn.execute("INSERT INTO google_cache VALUES ('P2','screen_pro','{}',?)", (new,))
    assert purge(conn) == 1
    assert conn.execute("SELECT COUNT(*) FROM google_cache").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM google_places").fetchone()[0] == 1
