from types import SimpleNamespace

from src.live.analyze import Page, Report, Signal
from src.live.brief import Brief, Point, make_brief, quote_found
from src.live.evaluate import ABSENCE_AS_FACT, ord_cat, present
from src.live.score import live_score

HTML = """<html><head><title>Slice House</title></head><body><h1>Slice House</h1>
<p>Family-run since 1998. 3 locations to serve you in Burnaby and Surrey.</p>
<a href="https://order.toasttab.com/online/slice">Order Online</a></body></html>"""
PAGES = [Page("https://slice.example/", HTML, "Slice House Family-run since 1998. 3 locations to serve you in "
                                               "Burnaby and Surrey. Order Online")]


def report() -> Report:
    sig = lambda k, v, st, d="": Signal(k, k, v, st, [], display=d)
    rep = Report(input_url="https://slice.example/", status="ok", final_url="https://slice.example/",
                 site_name="Slice House", pages=["https://slice.example/"])
    rep.signals = {
        "ordering_setup": sig("ordering_setup", "direct_online_ordering", "found", "Direct online ordering (toast)"),
        "ordering_platform": sig("ordering_platform", "toast", "found"),
        "delivery_marketplace_links": sig("delivery_marketplace_links", "not_found", "not_found"),
        "loyalty_program": sig("loyalty_program", "not_found", "not_found"),
        "email_signup": sig("email_signup", "not_found", "not_found"),
        "franchising": sig("franchising", "not_found", "not_found"),
        "owner_customer": sig("owner_customer", "no", "not_found"),
    }
    return rep


def fake_brief(quote="3 locations to serve you", loc_quote="3 locations to serve you") -> Brief:
    return Brief(business_name="Slice House", cuisine="pizza", location_count=3, location_quote=loc_quote,
                 ownership="independent", summary="A three-location pizza group ordering through Toast.",
                 key_points=[Point(point="Three locations", quote=quote, page_url="https://slice.example/"),
                             Point(point="Long history", quote="Family-run since 1998", page_url="https://slice.example/")],
                 owner_angle="Loyalty and email on top of their ordering.", discovery_questions=["Who handles marketing?"],
                 email_subject="Slice House regulars", email_body="Hi, ...\n[Your name], Owner")


class FakeClient:
    def __init__(self, brief):
        resp = SimpleNamespace(stop_reason="end_turn", parsed_output=brief, model="claude-opus-5-5",
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=500))
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=lambda **kw: resp))


def test_quote_found_ignores_case_and_punctuation():
    assert quote_found("3 Locations to serve you", PAGES)
    assert quote_found("family-run since 1998.", PAGES)
    assert not quote_found("Voted best pizza in Vancouver", PAGES)
    assert not quote_found("Slice", PAGES)          # too short to count as evidence


def test_make_brief_flags_unverified_quotes():
    out = make_brief(report(), PAGES, client=FakeClient(fake_brief(quote="Best pizza in Canada")))
    assert out["checks"]["points_total"] == 2
    assert out["checks"]["points_verified"] == 1
    assert out["checks"]["location_quote_verified"] is True


def test_focus_reaches_the_prompt_only_when_set():
    seen = []
    client = FakeClient(fake_brief())
    parse = client.beta.messages.parse
    client.beta.messages.parse = lambda **kw: (seen.append(kw["messages"][0]["content"]), parse(**kw))[1]
    make_brief(report(), PAGES, client=client, focus=["loyalty program", "branded mobile app"])
    make_brief(report(), PAGES, client=client)
    assert "selling only: loyalty program, branded mobile app" in seen[0]
    assert "FOCUS" not in seen[1]


def test_location_count_only_used_when_quote_verified():
    rep = report()
    good = make_brief(rep, PAGES, client=FakeClient(fake_brief()))
    bad = make_brief(rep, PAGES, client=FakeClient(fake_brief(loc_quote="We have 40 stores nationwide")))
    assert "3 locations" in "; ".join(live_score(rep, good)["reasons"])
    assert "1 location (lower bound)" in "; ".join(live_score(rep, bad)["reasons"])


def test_eval_category_mapping():
    assert ord_cat("not_observable") is None
    assert ord_cat("marketplace_and_app") == "marketplace"
    assert present("not_live") is True and present("not_found") is False and present("unclear") is None


def test_absence_as_fact_pattern():
    assert ABSENCE_AS_FACT.search("I noticed you don't have a loyalty program")
    assert ABSENCE_AS_FACT.search("There's no loyalty program yet")
    assert not ABSENCE_AS_FACT.search("I couldn't find a loyalty program on your website")


def test_location_pattern_skips_rankings():
    import re
    from src.live.analyze import LOCATIONS
    text = "Voted one of the top 5 restaurants in town. Now with 12 locations to serve you."
    hits = [m.group(1) for m in LOCATIONS.finditer(text)
            if not re.search(r"\b(top|best|of the|among|one of)\b", text[max(0, m.start() - 25):m.start()].lower())]
    assert hits == ["12"]
