"""Licence adapter tests using made-up rows shaped like each city's published fields."""
from src.common.config import load_yaml
from src.licences.adapters import map_row
from src.licences.fetchers import _point

SOURCES = load_yaml("licence_sources")["sources"]


def test_vancouver_row_maps_with_licence_id_key_and_coordinates():
    raw = {"licencenumber": "26-000001", "businessname": "EXAMPLE HOLDINGS INC", "businesstradename": "Example Cafe",
           "unit": "101", "house": "1234", "street": "Main St", "postalcode": "V5V 0A0", "status": "Pending",
           "issueddate": None, "businesssubtype": "Restaurant Class 1", "numberofemployees": "7",
           "localarea": "Mount Pleasant", "businesstype": "Restaurant", "_lat": 49.26, "_lon": -123.10}
    r = map_row("vancouver", SOURCES["vancouver"], raw)
    assert r["record_id"] == "vancouver:26-000001"
    assert r["address"] == "101 1234 Main St"
    assert r["trade_name"] == "Example Cafe"
    assert r["status"] == "Pending" and r["issued_date"] is None
    assert (r["lat"], r["lon"]) == (49.26, -123.10)


def test_undated_city_uses_normalised_name_and_address_key():
    cfg = SOURCES["surrey"]
    a = map_row("surrey", cfg, {"BusinessName": "Example Grill Ltd", "Address": "12345 72 Avenue",
                                "BusinessCategory": "Restaurant - No Alcohol"})
    b = map_row("surrey", cfg, {"BusinessName": "EXAMPLE GRILL", "Address": "12345 72 AVE",
                                "BusinessCategory": "Restaurant - No Alcohol"})
    assert a["record_id"] == b["record_id"]  # formatting edits must not create a 'new' business


def test_coquitlam_dates_and_coords_parse():
    raw = {"COL_FOLDER": "26 000001 00", "COLBUSINESSNAME": "Example Pho", "COL_BUSINESSADDR": "1 Example Rd",
           "INDATE": "20260912010057", "ISSUEDATE": "20261109000000", "U_STATUSCODEDESC": "Issued",
           "U_SUBCODEDESC": "Restaurant Sales", "LAT": 49.28, "LONG": -122.79}
    r = map_row("coquitlam", SOURCES["coquitlam"], raw)
    assert r["issued_date"] == "2026-11-09" and r["application_date"] == "2026-09-12"
    assert r["lat"] == 49.28


def test_polygon_geometry_gives_centroid():
    lat, lon = _point({"rings": [[[-123.0, 49.0], [-123.0, 49.2], [-122.8, 49.2], [-122.8, 49.0]]]})
    assert round(lat, 2) == 49.1 and round(lon, 2) == -122.9


def test_no_contact_fields_are_mapped():
    for cfg in SOURCES.values():
        mapped = " ".join(str(v) for v in cfg.get("field_map", {}).values()).lower()
        assert "phone" not in mapped and "email" not in mapped
