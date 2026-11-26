"""New-opening candidate rules, tested on made-up licence rows."""
from src.common.config import load_yaml
from src.common.db import connect
from src.licences.new_openings import NON_RESTAURANT, candidates, display_name

CHAINS = load_yaml("chains")["chains"]


def _add(conn, **r):
    base = dict(record_id=None, city=None, licence_id=None, name=None, trade_name=None, address=None,
                postal_code=None, status=None, issued_date=None, application_date=None, category=None, naics=None,
                employees=None, local_area=None, lat=None, lon=None, source_url="test", first_seen="2026-11-25",
                last_seen="2026-11-25")
    base.update(r)
    conn.execute(f"INSERT INTO licence_records ({','.join(base)}) VALUES ({','.join('?' * len(base))})",
                 list(base.values()))


def test_display_name_extracts_trading_name():
    assert display_name("1458057 BC LTD CHICKO CHICKEN") == "CHICKO CHICKEN"
    assert display_name("WEST COAST LTD DBA NORTH SHORE CAFE") == "NORTH SHORE CAFE"
    assert display_name("SUBZ RESTAURANT #1 O/A FIREHOUSE SUBS") == "FIREHOUSE SUBS"
    assert display_name("D & M LTD (AUSTIN FISH & CHIPS)") == "AUSTIN FISH & CHIPS"
    assert display_name("Example Noodle Bar") == "Example Noodle Bar"


def test_non_restaurant_formats_match_whole_words():
    assert NON_RESTAURANT.search("TAPS & TACOS FOOD TRUCK")
    assert NON_RESTAURANT.search("HILLTOP MARKET CONVENIENCE STORE")
    assert not NON_RESTAURANT.search("Trucking Good Pizza")   # 'truck' inside a longer word
    assert not NON_RESTAURANT.search("Example Thai Kitchen")


def test_vancouver_renewals_are_excluded_and_new_names_kept():
    conn = connect(":memory:")
    _add(conn, record_id="v:25-1", city="vancouver", licence_id="25-1", trade_name="Old Spot", status="Issued",
         issued_date="2025-03-01")
    _add(conn, record_id="v:26-1", city="vancouver", licence_id="26-1", trade_name="Old Spot", status="Issued",
         issued_date="2026-09-01")   # renewal of an existing name
    _add(conn, record_id="v:26-2", city="vancouver", licence_id="26-2", trade_name="New Spot", status="Pending")
    _add(conn, record_id="v:26-3", city="vancouver", licence_id="26-3", trade_name="Gone Spot",
         status="Gone Out of Business")
    names = {r["display_name"] for r in candidates(conn, "2026-06-01", CHAINS)}
    assert names == {"New Spot"}


def test_coquitlam_first_of_month_renewals_excluded():
    conn = connect(":memory:")
    _add(conn, record_id="c:1", city="coquitlam", trade_name="Batch Renewal", status="Issued",
         application_date="2026-09-01")
    _add(conn, record_id="c:2", city="coquitlam", trade_name="Real Opening", status="Issued",
         application_date="2026-09-12")
    _add(conn, record_id="c:3", city="coquitlam", trade_name="Pizza Hut", status="Issued",
         application_date="2026-09-12")
    names = {r["display_name"] for r in candidates(conn, "2026-06-01", CHAINS)}
    assert names == {"Real Opening"}
