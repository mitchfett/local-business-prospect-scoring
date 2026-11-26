"""Fingerprint tests on made-up HTML snippets."""
from src.collection.fingerprints import detect, is_owner_customer


def test_owner_site_detected():
    html = '<img src="//static-content.owner.com/brands/logos/x.png"><a href="https://example.app.ordersave.com/download-app">App</a>'
    assert is_owner_customer(html)


def test_delivery_and_ordering_links_detected():
    html = ('<a href="https://www.doordash.com/store/example-123">DoorDash</a>'
            '<a href="https://www.skipthedishes.com/example">Skip</a>'
            '<a href="https://order.toasttab.com/online/example">Order online</a>')
    found = detect(html)
    assert {"doordash", "skipthedishes", "toast"} <= set(found)
    assert found["toast"]["category"] == "direct_ordering"
    assert not is_owner_customer(html)


def test_plain_text_mentions_do_not_count():
    html = "<p>Also available on DoorDash and Uber Eats.</p>"
    assert detect(html) == {}
