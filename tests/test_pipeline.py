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
    assert domains.page_matches(street_only, "Makaam Modern Artisan Thai", "vancouver", "650 W 41ST AV")[0] is False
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


def test_pipeline_creates_needs_website_record(monkeypatch):
    monkeypatch.setattr(pipeline, "find_website", lambda *a, **k: {"url": None, "reason": "no guess matched",
                                                              "tried": [("makaam.ca", "no DNS")]})
    hs = FakeHS()
    out = pipeline.process(hs, LIC, None, dry_run=False)
    rec = hs.companies[out["hubspot_id"]]
    assert out["outcome"] == "needs_website"
    assert rec["ra_sync_key"] == "licence:vancouver:26-188530" and rec["ra_analysis_status"] == "needs_website"
    assert rec["name"] == "Makaam Modern Artisan Thai" and rec["city"] == "Vancouver" and "domain" not in rec
    assert "makaam.ca" in rec["description"] and rec["address"] == "650 W 41ST AV"
    assert pipeline.process(hs, LIC, None, dry_run=False)["outcome"] == "already_in_crm"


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
