from src.common.normalize import norm_address, norm_name, to_iso_date


def test_norm_name_strips_filler_and_punctuation():
    assert norm_name("The Noodle House Restaurant Ltd.") == norm_name("Noodle House")
    assert norm_name("Pho Ha (Kingsway)") == norm_name("pho ha")
    assert norm_name("Fish & Chips") == norm_name("Fish and Chips")


def test_norm_address_handles_units_and_street_types():
    assert norm_address("101-1234 Kingsway Avenue, Burnaby") == "1234 kingsway ave"
    assert norm_address("#5 1234 Kingsway Ave") == "1234 kingsway ave"
    assert norm_address("1234 KINGSWAY AVE") == "1234 kingsway ave"
    assert norm_address("no civic number") == ""


def test_to_iso_date_formats():
    assert to_iso_date(1774310400000) == "2026-03-24"          # ArcGIS epoch ms
    assert to_iso_date("20261008") == "2026-10-08"              # New Westminster
    assert to_iso_date("20260827000000") == "2026-08-27"        # Coquitlam
    assert to_iso_date("2026-10-02T00:00:00+00:00") == "2026-10-02"
    assert to_iso_date(None) is None
    assert to_iso_date("not a date") is None
