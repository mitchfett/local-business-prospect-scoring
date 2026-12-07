from src.common.db import connect
from src.licences import new_openings as no


def rows(conn, items):
    for r in items:
        conn.execute("INSERT INTO licence_records (record_id, city, licence_id, name, trade_name, address, category, "
                     "source_url, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (r["record_id"], r["city"], r.get("licence_id"), r.get("name"), r["trade_name"], r["address"],
                      r["category"], "https://example.test", "2026-11-25", "2026-11-25"))


def make(city, name, address, category="Restaurant - No Alcohol", licence_id=None):
    rid = f"{city}:{licence_id}" if licence_id else f"{city}:{name.lower()}|{address.lower()}"
    return {"record_id": rid, "city": city, "trade_name": name, "address": address, "category": category,
            "licence_id": licence_id}


def test_only_licences_missing_from_the_baseline_are_new():
    old = connect(":memory:")
    rows(old, [make("langley_township", "Booster Juice Cafe", "365 20202 66 AVE"),
               make("langley_township", "Donair Affair", "19993 96 AVE"),
               make("burnaby", "Nen", "7245 Canada Way", licence_id="001")])
    baseline = ("2026-11-25", {c: set(v) for c, v in no.build_baseline(old).items()})
    new = connect(":memory:")
    rows(new, [make("langley_township", "Booster Juice Cafe", "100 20202 66 AVE"),       # unit reformatted
               make("langley_township", "Donair Affair", "19963 96 AVE"),               # address corrected
               make("burnaby", "Nen", "7245 Canada Way", licence_id="001"),
               make("surrey", "Snapy Snacks", "Unit 115, 13660 GEORGE JCT"),            # surrey not in baseline
               make("burnaby", "Fresh Spot Cafe", "1 Kingsway", licence_id="002"),
               make("burnaby", "Flowguard Plumbing", "6776 135 ST", "Contractor - Plumbing/Heating", "003")])
    baseline[1]["surrey"] = set()
    out = no.undated_candidates(new, baseline, [])
    assert sorted(r["display_name"] for r in out) == ["Fresh Spot Cafe", "Snapy Snacks"]
    ids = {r["display_name"]: r["record_id"] for r in out}
    assert ids["Fresh Spot Cafe"] == "burnaby:002" and ids["Snapy Snacks"] == "surrey:snapysnacks|13660"


def test_street_number_ignores_units():
    assert no.street_number("CRU100-195 20728 WILLOUGHBY TOWN CENTRE DR") == "20728"
    assert no.street_number("Unit 119, 7500 120 ST") == "7500"
    assert no.street_number(None) == ""


def test_committed_baseline_has_no_names():
    text = no.BASELINE_PATH.read_text(encoding="utf-8").lower()
    assert "restaurant" not in text and "pizza" not in text
    as_of, cities = no.load_baseline()
    assert as_of == "2026-11-25" and set(cities) == set(no.UNDATED)


# ---- Socrata / CKAN fetchers -------------------------------------------------------------------------------
import json
from types import SimpleNamespace

from src.licences import fetchers


class FakeSession:
    def __init__(self, pages):
        self.pages, self.calls = list(pages), []

    def get(self, url, params):
        self.calls.append(params)
        body = self.pages.pop(0)
        return SimpleNamespace(status_code=200, json=lambda: body, text="")


def test_ckan_requests_only_mapped_fields_stops_at_old_rows_and_skips_cancelled():
    page = {"result": {"records": [
        {"_id": 1, "Operating Name": "New Cafe", "Issued": "2099-01-02", "Cancel Date": None},
        {"_id": 2, "Operating Name": "Closed Bar", "Issued": "2099-01-01", "Cancel Date": "2099-02-01"},
        {"_id": 3, "Operating Name": "Old Diner", "Issued": "1990-01-01", "Cancel Date": None}]}}
    s = FakeSession([page])
    rows = fetchers.fetch_ckan(s, "u", "rid", {"Category": "X"}, ["Operating Name", "Issued"], "Issued", 400,
                               "Cancel Date", page_size=3)
    assert [r["Operating Name"] for r in rows] == ["New Cafe"] and len(s.calls) == 1
    assert s.calls[0]["fields"] == "Operating Name,Issued,Cancel Date"          # never 'Client Name' or phones


def test_socrata_filters_by_recent_date_and_selects_fields():
    s = FakeSession([[{"tradename": "A"}]])
    rows = fetchers.fetch_socrata(s, "u", "x like '%F%'", ["tradename", "first_iss_dt"], "first_iss_dt", 400)
    assert rows == [{"tradename": "A"}]
    p = s.calls[0]
    assert p["$select"] == "tradename,first_iss_dt" and "first_iss_dt >= '" in p["$where"] and "(x like '%F%')" in p["$where"]
