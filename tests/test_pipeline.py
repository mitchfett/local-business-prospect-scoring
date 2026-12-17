from types import SimpleNamespace

from src.gtm import domains, pipeline
from test_gtm import OK, FakeHS

LIC = {"record_id": "vancouver:26-188530", "licence_id": "26-188530", "city": "vancouver",
       "display_name": "Makaam Modern Artisan Thai", "trade_name": "Makaam Modern Artisan Thai",
       "name": "MAKAAM HOLDINGS LTD.", "address": "650 W 41ST AV", "rule": "vancouver: new name in current folder year"}


def test_guesses_put_full_name_first_and_skip_generic():
    g = domains.guesses("Makaam Modern Artisan Thai", "vancouver")
    assert g[0] == "makaammodernartisanthai.ca" and "makaam.ca" in g and len(g) <= domains.MAX_GUESSES
    assert domains.guesses("The Restaurant Cafe", "vancouver") == []        # nothing distinctive to guess from
    assert all(not d.startswith("pho.") for d in domains.guesses("Pho Bistro", "vancouver"))   # too short


def test_page_match_needs_name_and_place():
    html = "<html><body><h1>Makaam Modern Artisan Thai</h1><p>Visit us on 41st, Vancouver BC</p></body></html>"
    assert domains.page_matches(html, "Makaam Modern Artisan Thai", "vancouver", "650 W 41ST AV")[0]
    other_city = "<h1>Makaam Modern Thai</h1><p>Calgary, Alberta</p>"
    assert domains.page_matches(other_city, "Makaam Modern Artisan Thai", "vancouver", None) == \
        (False, "name found but not city or street")
    assert not domains.page_matches("<h1>Thai food Vancouver</h1>", "Makaam Modern Artisan Thai", "vancouver", None)[0]
    street_only = "<h1>Makaam Modern</h1><p>650 W 41st Ave</p>"
    assert domains.page_matches(street_only, "Makaam Modern Artisan Thai", "vancouver", "650 W 41ST AV") == (True, "name + address")
    assert not domains.page_matches(street_only, "Makaam Modern Artisan Thai", "vancouver", "652 W 41ST AV")[0]
    street_word = "<h1>Makaam Modern</h1><p>We moved to Robson Street</p>"
    assert domains.page_matches(street_word, "Makaam Modern Artisan Thai", "vancouver", "1510 ROBSON ST")[0]


def test_parked_page_rejected():
    assert domains.page_matches("<p>makaam.ca - This domain may be for sale</p>", "Makaam", "vancouver", None) == \
        (False, "parked domain")


def test_find_website_tries_until_match(monkeypatch):
    monkeypatch.setattr(domains, "resolves", lambda d: d != "makaammodernartisanthai.ca")
    pages = {"https://makaammodernartisanthai.com/": "<h1>Some other business</h1>",
             "https://makaam.ca/": "<h1>Makaam Modern Artisan Thai</h1> Vancouver"}
    fetch = lambda url: ((SimpleNamespace(text=pages[url], url=url), "ok") if url in pages else (None, "http_404"))
    out = domains.find_website("Makaam Modern Artisan Thai", "vancouver", None, fetch)
    assert out["url"] == "https://makaam.ca/" and out["tried"][0] == ("makaammodernartisanthai.ca", "no DNS")


NO_SITE = {"url": None, "reason": "no guess matched", "tried": [("makaam.ca", "no DNS")]}


class FakeSF(FakeHS):
    name = "salesforce"


class FullHS(FakeHS):
    """A HubSpot account at the free plan's 1,000-company limit."""

    def create_company(self, props):
        from src.gtm.hubspot import HubSpotError
        raise HubSpotError(402, '{"message":"Portal 1 cannot create another COMPANY. It has exceeded the limit of 1000"}')


def test_needs_website_goes_to_the_waiting_list_crm_only(monkeypatch):
    monkeypatch.setattr(pipeline, "find_website", lambda *a, **k: NO_SITE)
    hs, sf = FakeHS(), FakeSF()
    out = pipeline.process([hs, sf], LIC, None, dry_run=False, waiting={"salesforce"})
    assert out["outcome"] == "needs_website" and not hs.companies and len(sf.companies) == 1
    rec = next(iter(sf.companies.values()))
    assert rec["ra_sync_key"] == "licence:vancouver:26-188530" and rec["ra_analysis_status"] == "needs_website"
    assert rec["name"] == "Makaam Modern Artisan Thai" and rec["city"] == "Vancouver" and "domain" not in rec
    assert "makaam.ca" in rec["description"] and rec["address"] == "650 W 41ST AV"
    # on the waiting list: no new search next week, even though HubSpot lacks it
    monkeypatch.setattr(pipeline, "find_website", lambda *a, **k: (_ for _ in ()).throw(AssertionError("searched")))
    assert pipeline.process([hs, sf], LIC, None, dry_run=False, waiting={"salesforce"})["outcome"] == "already_in_crm"


def test_needs_website_not_stored_without_a_waiting_list_crm(monkeypatch):
    monkeypatch.setattr(pipeline, "find_website", lambda *a, **k: NO_SITE)
    hs = FakeHS()
    assert pipeline.process(hs, LIC, None, dry_run=False, waiting={"salesforce"})["outcome"] == \
        "needs_website_not_stored"
    assert not hs.companies
    assert pipeline.process(hs, LIC, None, dry_run=False, waiting={"hubspot"})["outcome"] == "needs_website"


def test_full_crm_is_skipped_not_failed(monkeypatch):
    monkeypatch.setattr(pipeline, "find_website", lambda *a, **k: {"url": "https://makaam.ca/", "reason": "ok",
                                                                    "how": "guess", "tried": []})
    monkeypatch.setattr(pipeline, "analyze_url", lambda url: {**OK, "final_url": url, "input_url": url})
    hs, sf, full = FullHS(), FakeSF(), set()
    out = pipeline.process([hs, sf], LIC, None, dry_run=False, full=full, waiting={"salesforce"})
    assert out["outcome"] == "website_ok" and out["full"] == ["hubspot"] and full == {"hubspot"}
    assert len(sf.companies) == 1
    # every CRM it would go to is full: skip before any search
    monkeypatch.setattr(pipeline, "find_website", lambda *a, **k: (_ for _ in ()).throw(AssertionError("searched")))
    other = {**LIC, "record_id": "vancouver:26-1"}
    assert pipeline.process([FullHS()], other, None, dry_run=False, full={"hubspot"})["outcome"] == "crm_full"


def test_recheck_creates_found_site_in_the_other_crms(monkeypatch):
    sf = FakeSF({"7": {"name": "Makaam", "address": "650 W 41ST AV", "city": "Vancouver",
                       "ra_licence_id": "vancouver:26-188530", "ra_sync_key": "licence:vancouver:26-188530",
                       "ra_analysis_status": "needs_website", "ra_lane": "new_opening"}})
    sf.search_companies = lambda groups, props, limit: [{"id": "7", "properties": sf.companies["7"]}]
    hs = FakeHS()
    monkeypatch.setattr(pipeline, "find_website", lambda *a, **k: {"url": "https://makaam.ca/", "reason": "ok",
                                                                    "how": "search", "tried": []})
    analyze = lambda url: {**OK, "final_url": url, "input_url": url}
    counts = pipeline.run_recheck(sf, lambda: None, None, None, 28, 10, False, analyze, {}, [hs], set())
    assert counts == {"found_by_search_ok": 1} and sf.companies["7"]["ra_analysis_status"] == "ok"
    rec = next(iter(hs.companies.values()))
    assert rec["ra_sync_key"] == "licence:vancouver:26-188530" and rec["domain"] == "makaam.ca"
    assert rec["address"] == "650 W 41ST AV" and rec["ra_lane"] == "new_opening" and rec["city"] == "Vancouver"


def test_pipeline_analyses_a_confirmed_site(monkeypatch):
    monkeypatch.setattr(pipeline, "find_website", lambda *a, **k: {"url": "https://makaam.ca/", "reason": "name + city", "how": "guess",
                                                              "tried": []})
    monkeypatch.setattr(pipeline, "analyze_url", lambda url: {**OK, "final_url": url, "input_url": url})
    hs = FakeHS()
    out = pipeline.process(hs, LIC, None, dry_run=False)
    rec = hs.companies[out["hubspot_id"]]
    assert out["outcome"] == "website_ok" and rec["domain"] == "makaam.ca" and rec["ra_fit_score"] == 65.6
    assert rec["name"] == "Makaam Modern Artisan Thai"          # licence trade name, not the site's title


def test_possible_personal_name_skipped():
    person = {**LIC, "trade_name": None, "name": "Jane Q Smith", "display_name": "Jane Q Smith"}
    assert pipeline.process(FakeHS(), person, None, dry_run=False)["outcome"] == "skipped_possible_personal_name"
    numbered = {**LIC, "trade_name": None, "name": "1234567 B.C. LTD.", "display_name": "1234567 B.C. LTD."}
    assert pipeline.CORPORATE.search(numbered["name"])


def test_queue_analyses_company_given_a_website(monkeypatch):
    hs = FakeHS({"3": {"ra_licence_id": "vancouver:26-188530", "ra_sync_key": "licence:vancouver:26-188530",
                       "ra_analysis_status": "needs_website", "domain": "makaam.ca", "name": "Makaam"}})
    hs.search_companies = lambda groups, props, limit: [{"id": "3", "properties": hs.companies["3"]}]
    monkeypatch.setattr(pipeline, "analyze_url", lambda url: {**OK, "final_url": url, "input_url": url})
    counts = pipeline.run_queue(hs, 10, dry_run=False)
    assert counts == {"analysed_ok": 1} and len(hs.companies) == 1
    assert hs.companies["3"]["ra_analysis_status"] == "ok" and hs.companies["3"]["ra_fit_score"] == 65.6


SITE = "<h1>Makaam Modern Artisan Thai</h1><p>650 W 41st Ave, Vancouver BC</p><p>Menu and hours</p>"
NEWS = "<h1>Makaam Modern Artisan Thai opens</h1><p>A new Thai spot in Vancouver from the team behind...</p>"


def search_setup(monkeypatch, results, pages):
    monkeypatch.setattr(domains, "resolves", lambda d: False)             # every guess fails
    fetch = lambda url: ((SimpleNamespace(text=pages[url], url=url), "ok") if url in pages else (None, "http_404"))
    return fetch, (lambda q: [{"url": u, "title": "", "snippet": ""} for u in results])


def test_search_accepts_one_match_with_name_in_domain(monkeypatch):
    fetch, search = search_setup(monkeypatch, ["https://www.yelp.ca/biz/makaam", "https://eatmakaam.com/menu"],
                                 {"https://eatmakaam.com/": SITE})
    out = domains.find_website("Makaam Modern Artisan Thai", "vancouver", None, fetch, search)
    assert out["url"] == "https://eatmakaam.com/" and out["how"] == "search"
    assert not any("yelp" in d for d, _ in out["tried"])               # listing sites skipped without a fetch


def test_address_on_page_handles_directions_and_units():
    f = domains.address_on_page
    assert f("find us at 2904 west broadway, kitsilano", "2904 W BROADWAY")
    assert f("unit 2 - 498 sw marine dr", "498 SW MARINE DRIVE") and f("1005 granville st", "101-1005 GRANVILLE ST")
    assert not f("12904 west broadway", "2904 W BROADWAY") and not f("2904 main st", "2904 W BROADWAY")
    assert f("4460 west 10 ave", "4460 W 10TH AV") and not f("4460 west 100 ave", "4460 W 10TH AV")
    assert not f("anything", None) and not f("anything", "")


def test_multi_location_site_matches_on_its_locations_page(monkeypatch):
    monkeypatch.setattr(domains, "resolves", lambda d: d == "hulapoke.ca")
    pages = {"https://hulapoke.ca/": '<h1>Hula Poke</h1><a href="/about">About</a><a href="/locations">Locations</a>',
             "https://hulapoke.ca/locations": "<p>1076 Mainland Street</p>"}
    fetch = lambda url: ((SimpleNamespace(text=pages[url], url=url), "ok") if url in pages else (None, "http_404"))
    out = domains.find_website("Hula Poke", "vancouver", "1076 MAINLAND ST", fetch)
    assert out["url"] == "https://hulapoke.ca/" and out["how"] == "guess" and "address" in out["reason"]
    assert domains.find_website("Hula Poke", "vancouver", "9 OAK ST", fetch)["url"] is None


def test_logo_only_site_needs_the_exact_address(monkeypatch):
    page = "<img src=logo.png><p>1733 Commercial Dr, Vancouver</p>"
    fetch, search = search_setup(monkeypatch, ["https://belli.pizza/"], {"https://belli.pizza/": page})
    assert domains.find_website("Belli Pizza", "vancouver", "1733 COMMERCIAL DRIVE", fetch, search)["url"] == \
        "https://belli.pizza/"
    assert domains.find_website("Belli Pizza", "vancouver", "1500 COMMERCIAL DRIVE", fetch, search)["url"] is None


def test_different_spelling_at_the_same_address_goes_to_the_judge(monkeypatch):
    page = "<h1>Vennie's Subs</h1><p>1692 Venables St, Vancouver</p>"
    fetch, search = search_setup(monkeypatch, ["https://vennies.ca/"], {"https://vennies.ca/": page})
    args = ("Vinnie's Sub Shop", "vancouver", "1692 VENABLES ST", fetch, search)
    assert domains.find_website(*args)["url"] is None                     # never accepted by rule
    seen = []

    def judge(name, place, address, cands):
        seen.extend(cands)
        return {"domain": "vennies.ca", "confidence": "high", "reason": "spelling variant"}
    assert domains.find_website(*args, judge)["how"] == "search+claude"
    assert "1692 Venables" in seen[0]["address_excerpt"]


def test_directory_subdomain_does_not_count_as_the_business_domain():
    assert not domains.name_in_domain("lovelarte.some-directory.com", "Lovelarte Coffee")
    assert domains.name_in_domain("order.chaiwagon.com", "Chai Wagon")
    from src.gtm.search import NOT_OWN_SITE
    assert NOT_OWN_SITE.search("order.online") and not NOT_OWN_SITE.search("order.chaiwagon.com")


def test_live_retry_never_waits_for_retry_after():
    from src.live.analyze import LiveSession, live_retry
    assert live_retry().respect_retry_after_header is False
    from api.main import GuardedSession
    for s in (LiveSession(), GuardedSession()):
        assert s.get_adapter("https://x.ca").max_retries.respect_retry_after_header is False


def test_search_without_judge_leaves_unclear_cases(monkeypatch):
    fetch, search = search_setup(monkeypatch, ["https://thaifoodblog.ca/new-spots"],
                                 {"https://thaifoodblog.ca/": NEWS})
    out = domains.find_website("Makaam Modern Artisan Thai", "vancouver", None, fetch, search)
    assert out["url"] is None and "person" in out["reason"]


def test_judge_needs_high_confidence(monkeypatch):
    pages = {"https://thaifoodblog.ca/": NEWS, "https://mmat-vancouver.ca/": SITE}
    fetch, search = search_setup(monkeypatch, list(pages), pages)
    seen = {}

    def judge(name, place, address, cands, conf="high"):
        seen["domains"] = [c["domain"] for c in cands]
        return {"domain": "mmat-vancouver.ca", "confidence": seen.get("conf", "high"), "reason": "own menu"}
    out = domains.find_website("Makaam Modern Artisan Thai", "vancouver", None, fetch, search, judge)
    assert seen["domains"] == ["thaifoodblog.ca", "mmat-vancouver.ca"] and out["how"] == "search+claude"
    seen["conf"] = "medium"
    assert domains.find_website("Makaam Modern Artisan Thai", "vancouver", None, fetch, search, judge)["url"] is None


def test_claude_judge_rejects_answers_outside_the_candidates():
    from src.gtm.search import ClaudeJudge
    reply = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(
        type="text", text='{"domain": "none", "confidence": "high", "reason": "all are articles"}')])
    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=lambda **k: reply)))
    cand = [{"domain": "a.ca", "title": "", "snippet": "", "page_text": ""}]
    assert ClaudeJudge(client)("X", "Vancouver", None, cand)["domain"] is None
    reply.stop_reason = "refusal"
    assert ClaudeJudge(client)("X", "Vancouver", None, cand)["domain"] is None


def test_queue_skips_crm_sample_records(monkeypatch):
    hs = FakeHS({"9": {"domain": "hubspot.com", "name": "HubSpot"}})
    hs.search_companies = lambda groups, props, limit: [{"id": "9", "properties": hs.companies["9"]}]
    monkeypatch.setattr(pipeline, "analyze_url", lambda url: (_ for _ in ()).throw(AssertionError("analysed")))
    assert pipeline.run_queue(hs, 10, dry_run=False) == {"skipped_vendor_sample": 1}


def test_interleave_takes_turns_between_cities_newest_first():
    c = [{"city": "vancouver", "issued_date": f"2026-11-{d:02d}"} for d in (1, 2, 3)] + \
        [{"city": "coquitlam", "issued_date": "2026-10-01"}, {"city": "port_moody", "application_date": "2026-11-20"}]
    out = pipeline.interleave(c)
    assert [r["city"] for r in out[:3]] == ["port_moody", "vancouver", "coquitlam"]
    assert [r["issued_date"] for r in out if r["city"] == "vancouver"] == ["2026-11-03", "2026-11-02", "2026-11-01"]


def test_lookback_comes_from_flag_then_setting_then_default(monkeypatch):
    import pytest
    monkeypatch.delenv("LOOKBACK_DAYS", raising=False)
    assert pipeline.lookback_days() == 45
    monkeypatch.setenv("LOOKBACK_DAYS", "90")
    assert pipeline.lookback_days() == 90 and pipeline.lookback_days(30) == 30
    for bad in ("0", "400", "two weeks"):
        monkeypatch.setenv("LOOKBACK_DAYS", bad)
        with pytest.raises(ValueError):
            pipeline.lookback_days()


def test_domain_redirecting_to_social_is_not_a_website(monkeypatch):
    monkeypatch.setattr(domains, "resolves", lambda d: d == "lovelarte.ca")
    page = SimpleNamespace(text="<h1>Lovelarte</h1> 345 Robson St, Vancouver", url="https://www.instagram.com/lovelarte/")
    out = domains.find_website("Lovelarte Coffee", "vancouver", "345 ROBSON ST", lambda url: (page, "ok"))
    assert out["url"] is None and any("redirects to instagram" in w for _, w in out["tried"])


def test_one_word_name_needs_the_full_name_or_the_address():
    blog = "<h1>Daily news hub</h1><p>Vancouver news and opinion</p>"
    assert not domains.page_matches(blog, "The News Cafe", "vancouver", "855 BURRARD ST")[0]
    assert domains.page_matches("<h1>News Cafe</h1> Vancouver", "The News Cafe", "vancouver", "855 BURRARD ST")[0]
    assert domains.page_matches("<h1>Nuba</h1> 3116 West Broadway", "Nuba Cafe", "vancouver", "3116 W BROADWAY")[0]


def test_search_credit_exhausted_is_not_read_as_no_results():
    import pytest
    from src.gtm.search import BraveSearch, SearchUnavailable
    calls = []
    s = BraveSearch("k", SimpleNamespace(get=lambda *a, **k: calls.append(1) or SimpleNamespace(status_code=402)), 0)
    for _ in range(2):
        with pytest.raises(SearchUnavailable):
            s("cafe")
    assert s.out_of_credit and len(calls) == 1                         # doesn't keep asking


def test_recheck_survives_search_outage_and_leaves_the_record_due(monkeypatch):
    from src.gtm.search import SearchUnavailable
    hs = FakeHS({"1": {"name": "Makaam", "ra_licence_id": LIC["record_id"], "ra_sync_key": "licence:x",
                       "ra_analysis_status": "needs_website"}})
    before = dict(hs.companies["1"])
    monkeypatch.setattr(hs, "search_companies", lambda *a: [{"id": "1", "properties": before}])

    def down(*a, **k):
        raise SearchUnavailable("no credit")
    monkeypatch.setattr(pipeline, "find_website", down)
    assert pipeline.run_recheck(hs, lambda: None, None, None, 7, 10, False) == {"search_unavailable": 1}
    assert hs.companies["1"] == before


def test_name_made_of_the_street_needs_the_address():
    page = "<h1>Homer</h1><p>Learning app. Homer St. Vancouver office.</p>"
    assert not domains.page_matches(page, "Homer St Cafe and Bar", "vancouver", "898 HOMER ST")[0]
    assert domains.page_matches("<h1>Homer St Cafe</h1> 898 Homer Street", "Homer St Cafe and Bar", "vancouver",
                                "898 HOMER ST")[0]
