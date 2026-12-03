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


def test_brand_ownership_needs_the_full_brand_name():
    from src.scoring.build import brand_ownership
    own = {"pizza 64": {"o": "p64"}, "pizza garden": {"o": "pg"}, "vera's burger shack": {"o": "vera"}}
    assert brand_ownership("Hot Pie Pizza", own) is None
    assert brand_ownership("Pizza Garden", own)["o"] == "pg"
    assert brand_ownership("Vera’s Burger Shack (Pitt Meadows)", own)["o"] == "vera"
    assert brand_ownership("Pizza 640 Kitchen", own) is None
