import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from src.brief import restaurant, run, saas, writer
from src.brief.facts import FactSet, mentions
from src.common.config import load_yaml
from src.gtm.hubspot import HubSpotError
from src.gtm.pipeline import licence_date
from test_gtm import FakeHS

ANALYSIS = {"status": "ok", "input_url": "https://haisan.ca", "final_url": "https://www.haisan.ca/",
            "scoring_model": "v1", "pages_read": ["https://www.haisan.ca/"],
            "summary": {"fit_score": 55.1, "tier": "medium", "confidence": "medium"},
            "score": {"reasons": ["no direct ordering"]},
            "signals": {
                "ordering_setup": {"key": "ordering_setup", "label": "Online ordering", "value": "marketplace_only",
                                   "status": "found", "display": "Delivery apps only",
                                   "evidence": [{"url": "https://www.haisan.ca/order", "detail": "Order on DoorDash"}]},
                "loyalty_program": {"key": "loyalty_program", "label": "Loyalty program", "value": "not_found",
                                    "status": "not_found", "evidence": []},
                "pagespeed_mobile": {"key": "pagespeed_mobile", "label": "Mobile speed", "value": "41",
                                     "status": "found", "evidence": []},
                "branded_app": {"key": "branded_app", "label": "Branded mobile app", "value": "",
                                "status": "unknown", "evidence": []}}}
COMPANY = {"name": "Haisan", "domain": "haisan.ca", "city": "Vancouver", "address": "1 Commercial Dr",
           "licence_id": "26-1", "licence_date": "2026-10-02"}


def fake_search(results):
    calls = []

    def search(q):
        calls.append(q)
        return results
    search.calls = calls
    return search


def test_mentions_needs_the_name_not_a_common_word():
    assert mentions("No Bad Days opens on Nelson", "No Bad Days Vancouver")
    assert not mentions("nothing bad here, no days off", "No Bad Days")
    assert mentions("HAISAN to open", "Haisan") and not mentions("Haisans", "Haisan")
    assert not mentions("anything", "The Restaurant")


def test_restaurant_facts_keep_found_not_found_and_unknown_apart():
    fs = restaurant.collect(COMPANY, ANALYSIS, "<h1>Haisan</h1><p>Opening soon on Commercial Drive</p>")
    by = {f.label: f for f in fs.facts}
    assert by["Business licence"].value == "26-1, dated 2026-10-02"
    assert by["Online ordering"].value.startswith("Delivery apps only") and by["Online ordering"].untrusted
    assert by["Loyalty program"].kind == "not_found" and by["Branded mobile app"].kind == "unknown"
    assert by["Mobile speed"].volatile
    assert "Opening soon" in by["Homepage says 'opening soon'"].value


def test_fingerprint_ignores_volatile_facts():
    a = restaurant.collect(COMPANY, ANALYSIS, None)
    other = json.loads(json.dumps(ANALYSIS))
    other["signals"]["pagespeed_mobile"]["value"] = "77"
    assert restaurant.collect(COMPANY, other, None).fingerprint() == a.fingerprint()
    other["signals"]["loyalty_program"].update(status="found", value="present")
    assert restaurant.collect(COMPANY, other, None).fingerprint() != a.fingerprint()


def test_search_mentions_skip_listings_job_search_pages_and_other_businesses():
    search = fake_search([
        {"url": "https://ca.indeed.com/viewjob?jk=1", "title": "Line cook - Haisan", "snippet": "Vancouver"},
        {"url": "https://simplyhired.ca/search?q=cook", "title": "Cook jobs", "snippet": "Haisan and others"},
        {"url": "https://www.yelp.ca/biz/haisan", "title": "Haisan - Yelp", "snippet": ""},
        {"url": "https://dailyhive.com/vancouver/haisan", "title": "Haisan opens", "snippet": "tasting menu"},
        {"url": "https://dailyhive.com/vancouver/other", "title": "Another spot opens", "snippet": "ramen"},
        {"url": "https://www.haisan.ca/", "title": "Haisan", "snippet": "own site"}])
    fs = restaurant.collect(COMPANY, None, None, search)
    got = [(f.label, f.source) for f in fs.facts if f.kind == "search"]
    assert got == [("Job post", "https://ca.indeed.com/viewjob?jk=1"),
                   ("Press mention", "https://dailyhive.com/vancouver/haisan")]
    assert all(f.untrusted for f in fs.facts if f.kind == "search")


def test_saas_name_and_board_link():
    assert saas.name_from_title("Agentic Infrastructure - Vercel", "vercel.com") == "Vercel"
    assert saas.name_from_title("Home", "acme.io") == "Acme"
    assert saas.board_from_html('<a href="https://job-boards.greenhouse.io/acme/jobs/1">') == ("greenhouse", "acme")
    assert saas.board_from_html('<a href="https://jobs.ashbyhq.com/acme-inc">') == ("ashby", "acme-inc")
    assert saas.board_from_html('<a href="https://jobs.lever.co/acme">') == ("lever", "acme")
    assert saas.board_from_html("<p>no board</p>") is None


def test_board_facts_count_teams_gtm_roles_and_tools():
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    recent, old = (now - timedelta(days=3)).isoformat(), (now - timedelta(days=90)).isoformat()
    jobs = [{"title": "Account Executive", "team": "Sales", "location": "Remote", "posted": recent, "url": "u1",
             "text": "You will live in Salesforce and Outreach."},
            {"title": "Revenue Operations Manager", "team": "Sales", "location": "NYC", "posted": recent, "url": "u2",
             "text": "Own Salesforce and HubSpot, build in Clay."},
            {"title": "Backend Engineer", "team": "Engineering", "location": "Remote", "posted": old, "url": "u3",
             "text": "Python. We salesforce-proof nothing."}]
    fs = FactSet({"name": "Acme"})
    saas.board_facts(fs, "greenhouse", "acme", {"company": "Acme", "jobs": jobs}, "linked", load_yaml("briefs/saas")["tools"],
                     now=now)
    by = {f.label: f.value for f in fs.facts}
    assert by["Open roles"] == "3" and by["Open roles by team"] == "Sales 2, Engineering 1"
    assert by["Roles posted in the last 30 days"] == "2"
    assert "Revenue Operations Manager" in by["Revenue or sales operations roles open"]
    assert "Backend Engineer" not in by["Go-to-market roles open"]
    assert by["Tools named in job descriptions"].startswith("Salesforce (2 posts)") and "Clay (1 posts)" in \
        by["Tools named in job descriptions"]


def test_guessed_board_must_belong_to_the_company():
    other = {"company": "Acme Plumbing Supply", "jobs": [{"title": "Driver", "text": "Join Acme Plumbing", "team": None,
                                                         "location": None, "posted": None, "url": None}]}
    assert not saas.board_is_theirs(other, "Zenith", "zenith.io")
    assert saas.board_is_theirs({"company": "Zenith", "jobs": []}, "Zenith", "zenith.io")
    assert saas.board_is_theirs({"company": None, "jobs": [dict(other["jobs"][0], text="apply at zenith.io")]},
                                "Zenith", "zenith.io")


def brief_for(fs, **over):
    ids = [f.id for f in fs.facts]
    b = {"stage": {"value": "pre_opening", "sources": [ids[0]]},
         "snapshot": {"text": "New tasting-menu spot <b>", "sources": [ids[0], "f999"]},
         "why_now": {"text": "Licensed in October", "sources": [ids[0]]},
         "current_stack": [{"text": "Delivery apps only", "sources": [ids[-1]]},
                           {"text": "Unsupported claim", "sources": []}],
         "gaps": [], "opener": "Hi", "questions": ["How do orders come in?"], "unknowns": ["POS unknown"]}
    b.update(over)
    return b


def test_validate_drops_unknown_ids_and_unsourced_claims():
    fs = restaurant.collect(COMPANY, ANALYSIS, None)
    b = writer.validate(brief_for(fs), {f.id for f in fs.facts})
    assert b["snapshot"]["sources"] == ["f1"]
    assert [c["text"] for c in b["current_stack"]] == ["Delivery apps only"]


def test_html_escapes_page_text_and_numbers_sources():
    fs = restaurant.collect(COMPANY, ANALYSIS, None)
    b = writer.validate(brief_for(fs), {f.id for f in fs.facts})
    out = writer.to_html(b, fs, "restaurant")
    assert "&lt;b&gt;" in out and "<sup>[1]</sup>" in out and "<sup>[2]</sup>" in out
    assert out.count("<li>[") == 2                       # two facts cited -> two sources listed


def test_writer_schema_limits_sources_to_real_fact_ids():
    fs = restaurant.collect(COMPANY, ANALYSIS, None)
    seen = {}
    reply = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text",
                                                                              text=json.dumps(brief_for(fs)))])

    def create(**k):
        seen.update(k)
        return reply
    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    w = writer.BriefWriter(load_yaml("briefs/restaurant"), client)
    assert w(fs)["why_now"]["text"] == "Licensed in October"
    sch = seen["output_config"]["format"]["schema"]
    assert sch["properties"]["snapshot"]["properties"]["sources"]["items"]["enum"] == [f.id for f in fs.facts]
    assert "untrusted" in seen["system"] and "independent restaurants" in seen["system"]
    reply.stop_reason = "max_tokens"
    assert w(fs) is None


class NoteHS(FakeHS):
    def __init__(self, companies, notes_allowed=True):
        super().__init__(companies, lagged=False)
        self.notes, self.notes_allowed = [], notes_allowed

    def search_companies(self, groups, props, limit):
        return [{"id": i, "properties": p} for i, p in self.companies.items()][:limit]

    def create_note(self, cid, body, when):
        if not self.notes_allowed:
            raise HubSpotError(403, "missing scope")
        self.notes.append((cid, body))
        return {"id": "n1"}


def run_once(hs, fact_hash=None):
    calls = []
    no_fetch = lambda: (lambda u: (None, "x"))

    def w(f):
        calls.append(f)
        return writer.validate(brief_for(f), {x.id for x in f.facts})
    if fact_hash == "same":
        fs = run.restaurant_facts(dict(hs.companies["1"]), no_fetch, None, lambda url: ANALYSIS)
        hs.companies["1"]["ra_brief_hash"] = fs.fingerprint()
    out = run.run_briefs(hs, w, no_fetch, None, lambda url: ANALYSIS, 28, 10, False)
    return out, calls


def test_run_briefs_writes_a_note_and_summary():
    hs = NoteHS({"1": {"name": "Haisan", "domain": "haisan.ca", "ra_licence_id": "vancouver:26-1"}})
    out, calls = run_once(hs)
    assert out == {"written_note": 1} and len(hs.notes) == 1 and "Sources" in hs.notes[0][1]
    p = hs.companies["1"]
    assert p["ra_brief_summary"].startswith("pre opening: Licensed in October") and p["ra_brief_hash"]


def test_run_briefs_skips_the_model_when_facts_are_unchanged():
    hs = NoteHS({"1": {"name": "Haisan", "domain": "haisan.ca", "ra_licence_id": "vancouver:26-1"}})
    out, calls = run_once(hs, fact_hash="same")
    assert out == {"unchanged": 1} and calls == [] and hs.notes == []


def test_run_briefs_falls_back_to_the_property_without_notes_scope():
    hs = NoteHS({"1": {"name": "Haisan", "domain": "haisan.ca", "ra_licence_id": "vancouver:26-1"}},
                notes_allowed=False)
    out, _ = run_once(hs)
    assert out == {"written_property_only": 1} and "# Account brief" in hs.companies["1"]["ra_brief_summary"]


def test_licence_date_takes_the_latest_valid_date():
    assert licence_date({"issued_date": "2026-06-04", "application_date": "2026-05-01"}) == "2026-06-04"
    assert licence_date({"issued_date": None, "application_date": "2026-05-01T00:00:00"}) == "2026-05-01"
    assert licence_date({"issued_date": "", "application_date": None}) is None
