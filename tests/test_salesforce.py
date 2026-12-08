from types import SimpleNamespace

from src.common.config import load_yaml
from src.gtm.salesforce import Salesforce, field_metadata


def test_field_metadata_for_each_type():
    by = {f["name"]: field_metadata(f) for f in load_yaml("salesforce")["fields"]}
    assert by["RA_Fit_Score"]["type"] == "Number" and by["RA_Fit_Score"]["precision"] == 5
    tier = by["RA_Tier"]["valueSet"]
    assert tier["restricted"] and [v["fullName"] for v in tier["valueSetDefinition"]["value"]] == ["high", "medium", "low"]
    assert by["RA_Sync_Key"]["externalId"] and by["RA_Sync_Key"]["unique"]
    assert by["RA_Retention_Signals"]["type"] == "MultiselectPicklist"
    assert all(len(m.get("inlineHelpText", "")) <= 255 for m in by.values())


def test_hubspot_and_salesforce_configs_cover_the_same_fields():
    from src.gtm.salesforce import STANDARD
    # a HubSpot custom property either has a Salesforce custom field or maps to a standard Lead field (e.g. Email)
    hs = {p["name"].removeprefix("ra_") for p in load_yaml("hubspot")["properties"] if p["name"] not in STANDARD}
    sf = {f["name"].removeprefix("RA_").lower() for f in load_yaml("salesforce")["fields"]}
    assert hs == sf


class FakeSession:
    def __init__(self, statuses):
        self.statuses, self.logins, self.calls = list(statuses), 0, []

    def post(self, url, **kw):
        self.logins += 1
        return SimpleNamespace(status_code=200, json=lambda: {
            "access_token": f"t{self.logins}", "instance_url": "https://x.my.salesforce.com",
            "id": "https://login.salesforce.com/id/00D1/005ABC"})

    def request(self, method, url, headers, **kw):
        self.calls.append(headers["Authorization"])
        code = self.statuses.pop(0)
        return SimpleNamespace(status_code=code, content=b"{}", text="", json=lambda: {"ok": code})


def test_login_reads_user_id_and_relogs_once_on_expired_token():
    s = FakeSession([401, 200])
    sf = Salesforce("x.my.salesforce.com", "id", "secret", session=s)
    assert sf.request("GET", "/services/data") == {"ok": 200}
    assert s.logins == 2 and s.calls == ["Bearer t1", "Bearer t2"] and sf.user_id == "005ABC"


# ---- CRM interface ---------------------------------------------------------------------------------------------
import pytest

from src.gtm import crm, pipeline
from src.gtm.salesforce import soql_where, to_sf
from test_gtm import OK, FakeHS
from test_pipeline import LIC


def test_to_sf_maps_names_cuts_text_and_rejects_unknown_properties():
    out = to_sf({"name": "Haisan", "domain": "haisan.ca", "city": "x" * 60, "ra_fit_score": 55.1, "ra_tier": "",
                 "ra_retention_signals": "loyalty_found;email_unknown"})
    assert out == {"Company": "Haisan", "Website": "haisan.ca", "City": "x" * 40, "RA_Fit_Score__c": 55.1,
                   "RA_Tier__c": None, "RA_Retention_Signals__c": "loyalty_found;email_unknown"}
    with pytest.raises(ValueError):
        to_sf({"hs_lead_status": "NEW"})


def test_hubspot_filters_become_soql():
    from src.brief.run import brief_filters
    from src.gtm.pipeline import QUEUE_FILTERS
    assert soql_where(QUEUE_FILTERS) == ("(RA_Analysis_Status__c = 'needs_website' AND Website != null) OR "
                                         "(RA_Analysis_Status__c = null AND Website != null)")
    where = soql_where(brief_filters(28))
    assert "RA_Licence_Id__c != null" in where and "RA_Brief_Updated__c = null" in where
    assert __import__("re").search(r"RA_Brief_Updated__c < \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\)", where)
    assert soql_where([[{"propertyName": "name", "operator": "EQ", "value": "Wick's Cafe"}]]) == \
        r"(Company = 'Wick\'s Cafe')"


class FakeSF(FakeHS):
    name = "salesforce"


def test_process_writes_to_each_crm_missing_the_licence_and_analyses_once(monkeypatch):
    monkeypatch.setattr(pipeline, "find_website", lambda *a, **k: {"url": "https://makaam.ca/", "reason": "ok",
                                                                 "how": "guess", "tried": []})
    seen = []
    monkeypatch.setattr(pipeline, "analyze_url", lambda url: seen.append(url) or {**OK, "final_url": url,
                                                                                   "input_url": url})
    hs, sf = FakeHS(), FakeSF()
    out = pipeline.process([hs, sf], LIC, None, dry_run=False)
    assert len(seen) == 1 and len(hs.companies) == 1 and len(sf.companies) == 1
    assert out["ids"].startswith("hubspot:") and ";salesforce:" in out["ids"]
    assert pipeline.process([hs, sf], LIC, None, dry_run=False)["outcome"] == "already_in_crm"
    sf2 = FakeSF()                                   # a CRM added later gets backfilled, HubSpot left alone
    out = pipeline.process([hs, sf2], LIC, None, dry_run=False)
    assert out["ids"].startswith("salesforce:") and len(hs.companies) == 1 and len(sf2.companies) == 1


def test_copy_fills_only_missing_records_and_fields():
    src = FakeHS({"1": {"name": "Haisan", "ra_sync_key": "licence:v:1", "ra_tier": "high", "ra_brief_hash": "abc"}})
    src.search_companies = lambda groups, props, limit: [{"id": i, "properties": p} for i, p in src.companies.items()]
    dst = FakeSF()
    assert crm.copy(src, dst) == {"create": 1}
    rec = next(iter(dst.companies.values()))
    assert rec["ra_tier"] == "high" and "ra_brief_hash" not in rec
    rec["ra_tier"] = "medium"                        # an edit made in the target is kept
    assert crm.copy(src, dst) == {"same": 1} and rec["ra_tier"] == "medium"


def test_memo_writer_writes_each_fact_set_once():
    from src.brief.run import MemoWriter
    calls = []
    fs =SimpleNamespace(fingerprint=lambda: "h1")
    mw = MemoWriter(lambda f: calls.append(f) or {"ok": 1})
    assert mw(fs) == mw(fs) and len(calls) == 1


def test_crms_setting():
    assert crm.configured("HubSpot, salesforce,hubspot") == ["hubspot", "salesforce"]
    with pytest.raises(ValueError):
        crm.configured("pipedrive")


def test_classic_note_text_keeps_structure_and_citations():
    from src.gtm.salesforce import html_to_text
    out = html_to_text("<h2>Snapshot</h2><p>New spot &amp; bar<sup>[1]</sup></p><ul><li>Delivery apps</li></ul>")
    assert out == "Snapshot\nNew spot & bar [1]\n- Delivery apps"


def test_assignment_rule_runs_on_create_only():
    s = FakeSession([201, 204])
    sf = Salesforce("x.my.salesforce.com", "id", "secret", session=s)
    seen = []
    orig = s.request
    s.request = lambda method, url, headers, **kw: seen.append(headers.get("Sforce-Auto-Assign")) or orig(method, url, headers, **kw)
    sf.create_company({"name": "Haisan"})
    sf.update_company("00Q1", {"ra_tier": "high"})
    assert seen == ["TRUE", "FALSE"]
