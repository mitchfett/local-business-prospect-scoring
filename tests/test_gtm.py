from datetime import datetime, timezone

import pytest

from src.gtm import mapping
from src.gtm.hubspot import HubSpot, HubSpotError
from src.gtm.sync import upsert

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
OK = {"status": "ok", "input_url": "https://meneds.ca", "final_url": "https://www.meneds.ca/", "site_name": "Me-n-Ed's",
      "scoring_model": "v1", "pages_read": ["https://meneds.ca/"],
      "summary": {"fit_score": 65.6, "tier": "medium", "confidence": "high", "ordering_setup": "direct_online_ordering",
                  "ordering_platform": "bigholler", "delivery_apps": None, "loyalty": "not_found",
                  "email_signup": "found", "mobile_app": "unknown", "locations_stated": 5,
                  "already_owner_customer": False},
      "signals": {"ordering_setup": {"label": "Online ordering", "status": "found",
                                     "evidence": [{"url": "http://app.bigholler.com/r/meneds"}]}},
      "score": {"reasons": ["direct ordering, no loyalty"]}}


class FakeHS(HubSpot):
    """Stands in for the API: keeps companies in memory and records writes. Like the real search index, search
    does not see companies created during the test (lagged=True); direct reads by sync key always do."""

    def __init__(self, companies=None, lagged=True, conflict_once=None):
        self.companies, self.writes, self.calls = dict(companies or {}), [], 0
        self.indexed = set(self.companies) if lagged else None
        self.conflict_once = conflict_once     # a record another run creates just before ours

    def get_company_by(self, prop, value, props):
        hits = [{"id": i, "properties": p} for i, p in self.companies.items() if p.get(prop) == value]
        return hits[0] if hits else None

    def find_company(self, prop, value, props):
        hits = [{"id": i, "properties": p} for i, p in self.companies.items()
                if p.get(prop) == value and (self.indexed is None or i in self.indexed)]
        if len(hits) > 1:
            raise HubSpotError(409, "duplicate")
        return hits[0] if hits else None

    def create_company(self, props):
        if self.conflict_once:
            cid, other = self.conflict_once
            self.companies[cid], self.conflict_once = other, None
            raise HubSpotError(409, "ra_sync_key already exists")
        cid = str(100 + len(self.companies))
        self.companies[cid] = dict(props)
        self.writes.append(("create", cid, props))
        return {"id": cid}

    def update_company(self, cid, props):
        self.companies[cid].update(props)
        self.writes.append(("update", cid, props))
        return {"id": cid}


def test_domain_of():
    assert mapping.domain_of("https://www.MenEds.ca/menu?x=1") == "meneds.ca"
    assert mapping.domain_of("meneds.ca") == "meneds.ca"
    assert mapping.domain_of(None) is None


def test_properties_keep_three_states():
    p = mapping.to_properties(OK, NOW)
    assert p["ra_retention_signals"] == "loyalty_not_found;email_found;app_unknown"
    assert p["ra_ordering"] == "direct: bigholler"
    assert p["ra_last_analyzed"] == "2026-12-03T12:00:00Z"
    assert "bigholler" in p["description"] and "Locations stated on site: 5" in p["description"]


def test_failed_analysis_keeps_old_findings():
    p = mapping.to_properties({"status": "error:ConnectTimeout", "scoring_model": "v1"}, NOW)
    assert p["ra_analysis_status"] == "unreachable"
    assert "ra_fit_score" not in p and "description" not in p


def test_ordering_text_variants():
    assert mapping.ordering_text({"ordering_setup": "marketplace_only", "delivery_apps": "doordash;ubereats"}) == \
        "delivery apps only (doordash, ubereats)"
    assert mapping.ordering_text({"ordering_setup": "direct_online_ordering", "ordering_platform": None,
                                  "delivery_apps": "doordash"}) == "direct: platform not identified; delivery apps: doordash"


def test_changed_ignores_formatting():
    cur = {"ra_fit_score": "65.6", "ra_retention_signals": "email_found;loyalty_not_found;app_unknown"}
    assert mapping.changed(cur, {"ra_fit_score": 65.6, "ra_retention_signals": "loyalty_not_found;email_found;app_unknown"}) == {}
    assert mapping.changed(cur, {"ra_fit_score": 70.0}) == {"ra_fit_score": 70.0}


def test_create_then_rerun_is_unchanged():
    hs = FakeHS()
    first = upsert(hs, OK)
    assert first["action"] == "create" and hs.companies[first["hubspot_id"]]["domain"] == "meneds.ca"
    second = upsert(hs, OK)
    assert second["action"] == "unchanged" and second["hubspot_id"] == first["hubspot_id"]
    assert len(hs.companies) == 1
    assert list(hs.writes[-1][2]) == ["ra_last_analyzed"]   # rerun only stamps the check time


def test_update_sends_only_changes():
    hs = FakeHS()
    upsert(hs, OK)
    newer = {**OK, "summary": {**OK["summary"], "loyalty": "found", "fit_score": 60.1}}
    out = upsert(hs, newer)
    assert out["action"] == "update" and "ra_retention_signals" in out["changed"] and "ra_fit_score" in out["changed"]
    assert "name" not in hs.writes[-1][2]


def test_dry_run_writes_nothing():
    hs = FakeHS()
    assert upsert(hs, OK, dry_run=True)["action"] == "create"
    assert hs.writes == [] and hs.companies == {}


def test_licence_id_is_the_key_when_given():
    hs = FakeHS({"7": {"ra_licence_id": "vancouver:26-1", "name": "Slice House"}})
    out = upsert(hs, OK, licence_id="vancouver:26-1")
    assert out["hubspot_id"] == "7" and hs.companies["7"]["domain"] == "meneds.ca"


def test_duplicate_domains_stop_instead_of_guessing():
    hs = FakeHS({"1": {"domain": "meneds.ca"}, "2": {"domain": "meneds.ca"}})
    with pytest.raises(HubSpotError):
        upsert(hs, OK)


class FakeResp:
    def __init__(self, code, body=None, headers=None):
        self.status_code, self._b, self.headers = code, body or {}, headers or {}
        self.content, self.text = b"x", str(body)

    def json(self):
        return self._b


class FakeSession:
    def __init__(self, responses):
        self.responses, self.headers, self.seen = list(responses), {}, []

    def request(self, method, url, **kw):
        self.seen.append((method, url))
        return self.responses.pop(0)


def test_client_retries_429_then_succeeds(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    s = FakeSession([FakeResp(429, headers={"Retry-After": "1"}), FakeResp(200, {"results": []})])
    hs = HubSpot(token="t", session=s)
    assert hs.request("GET", "/x") == {"results": []} and hs.calls == 2


def test_client_raises_on_4xx():
    hs = HubSpot(token="t", session=FakeSession([FakeResp(400, {"message": "bad"})]))
    with pytest.raises(HubSpotError):
        hs.request("GET", "/x")


def test_rerun_right_after_create_does_not_duplicate():
    """The bug the first live run hit: search had not indexed the new company yet."""
    hs = FakeHS(lagged=True)
    upsert(hs, OK)
    upsert(hs, OK)
    assert len(hs.companies) == 1


def test_hand_made_company_is_adopted():
    hs = FakeHS({"5": {"domain": "meneds.ca", "name": "Me-n-Ed's (added by rep)"}})
    out = upsert(hs, OK)
    assert out["hubspot_id"] == "5" and hs.companies["5"]["ra_sync_key"] == "domain:meneds.ca"
    assert hs.companies["5"]["name"] == "Me-n-Ed's (added by rep)"


def test_create_race_falls_back_to_update():
    hs = FakeHS(conflict_once=("9", {"ra_sync_key": "domain:meneds.ca", "domain": "meneds.ca"}))
    out = upsert(hs, OK)
    assert out["action"] == "update" and out["hubspot_id"] == "9" and len(hs.companies) == 1
