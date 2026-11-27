from src.collection.lookup import licence_civic
from src.discovery.screen import chain_match


def test_licence_civic_drops_leading_unit():
    assert licence_civic("109 2838 E HASTINGS ST") == "2838 e hastings st"
    assert licence_civic("F28 555 W HASTINGS ST") == "555 w hastings st"
    assert licence_civic("4112 650 W 41ST AV") == "650 w 41st ave"


def test_licence_civic_keeps_plain_address():
    assert licence_civic("1280 ROBSON ST") == "1280 robson st"
    assert licence_civic("1199 PACIFIC BOULEVARD") == "1199 pacific blvd"


def test_chain_match_ampersand_spacing():
    chains = ["a&w", "subway"]
    assert chain_match("A & W Restaurant", chains) == "a&w"
    assert chain_match("A&W Pacific Central Station", chains) == "a&w"
    assert chain_match("Rice & Noodle", chains) is None
