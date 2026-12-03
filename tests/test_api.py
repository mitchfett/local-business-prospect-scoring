import time

import pytest
import requests
from fastapi.testclient import TestClient

import api.main as m
from src.common.netguard import GuardedAdapter, UnsafeURL, check_url
from test_live import report

KEY = {"X-API-Key": "test-key"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("ANALYZER_API_KEY", "test-key")
    m._calls.clear()
    yield


@pytest.fixture
def client():
    return TestClient(m.app)


def fake_analyze(url, run_pagespeed=False, session=None):
    return report(), []


def test_health(client):
    assert client.get("/health").json()["ok"] is True


def test_key_required(client, monkeypatch):
    assert client.post("/analyze", json={"url": "https://slice.example/"}).status_code == 401
    assert client.post("/analyze", json={"url": "https://slice.example/"}, headers={"X-API-Key": "nope"}).status_code == 401
    monkeypatch.delenv("ANALYZER_API_KEY")
    assert client.post("/analyze", json={"url": "https://slice.example/"}, headers=KEY).status_code == 503


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://localhost/", "http://169.254.169.254/latest/meta-data/",
                                 "http://10.0.0.5/", "http://[::1]/", "file:///etc/passwd", "ftp://93.184.215.14/",
                                 "http://93.184.215.14:8080/", "http://user:pw@93.184.215.14/"])
def test_unsafe_urls_rejected(client, url):
    with pytest.raises(UnsafeURL):
        check_url(url)
    r = client.post("/analyze", json={"url": url}, headers=KEY)
    assert r.status_code == 400 and "not allowed" in r.json()["detail"]


def test_public_ip_allowed():
    check_url("https://93.184.215.14/")


def test_redirect_hops_are_checked():
    s = requests.Session()
    s.mount("http://", GuardedAdapter())
    with pytest.raises(UnsafeURL):
        s.get("http://127.0.0.1:80/")


def test_analyze_returns_flat_summary(client, monkeypatch):
    monkeypatch.setattr(m, "analyze", fake_analyze)
    monkeypatch.setattr(m, "check_url", lambda u: None)
    r = client.post("/analyze", json={"url": "slice.example"}, headers=KEY)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["input_url"] == "https://slice.example"
    s = body["summary"]
    assert s["ordering_platform"] == "toast" and s["loyalty"] == "not_found" and s["mobile_app"] == "unknown"
    assert s["already_owner_customer"] is False and 0 <= s["fit_score"] <= 100
    assert body["scoring_model"] == m.SCORING_MODEL


def test_site_failure_is_a_normal_result(client, monkeypatch):
    blocked = report()
    blocked.status, blocked.signals = "robots_disallowed", {}
    monkeypatch.setattr(m, "analyze", lambda *a, **k: (blocked, []))
    monkeypatch.setattr(m, "check_url", lambda u: None)
    r = client.post("/analyze", json={"url": "https://slice.example/"}, headers=KEY)
    assert r.status_code == 200 and r.json()["status"] == "robots_disallowed" and "summary" not in r.json()


def test_timeout_is_a_normal_result(client, monkeypatch):
    monkeypatch.setattr(m, "analyze", lambda *a, **k: (time.sleep(0.5), fake_analyze(""))[1])
    monkeypatch.setattr(m, "check_url", lambda u: None)
    monkeypatch.setattr(m, "HARD_LIMIT_S", 0.05)
    r = client.post("/analyze", json={"url": "https://slice.example/"}, headers=KEY)
    assert r.status_code == 200 and r.json()["status"] == "timeout"
    time.sleep(0.6)   # let the slot free up for later tests


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(m, "analyze", fake_analyze)
    monkeypatch.setattr(m, "check_url", lambda u: None)
    monkeypatch.setattr(m, "RATE_PER_MIN", 2)
    codes = [client.post("/analyze", json={"url": "https://slice.example/"}, headers=KEY).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
