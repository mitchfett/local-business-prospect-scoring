from src.extraction.seo import PRICE, _types


def test_types_walks_graph_and_lists():
    blob = {"@context": "https://schema.org", "@graph": [
        {"@type": "WebSite"}, {"@type": ["Restaurant", "LocalBusiness"], "address": {"@type": "PostalAddress"}}]}
    assert _types(blob) == {"website", "restaurant", "localbusiness", "postaladdress"}


def test_price_pattern_matches_with_and_without_dollar_sign():
    assert len(PRICE.findall("Margherita $14.50  Pepperoni 16.95  Large $22")) == 3
    assert PRICE.findall("Open 11 to 9, call 604 555 0199") == []
