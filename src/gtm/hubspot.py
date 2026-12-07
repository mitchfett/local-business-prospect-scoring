"""Minimal HubSpot CRM client: retries with backoff, property setup that is safe to re-run, company lookup and
writes. Auth is a service key (HUBSPOT_TOKEN), sent as a Bearer token."""
from __future__ import annotations

import os
import time
from urllib.parse import quote

import requests

from ..common.config import load_yaml
from .crm import CRMError

BASE = "https://api.hubapi.com"


class HubSpotError(CRMError):
    def __init__(self, status: int, body: str):
        super().__init__("HubSpot", status, body)


class HubSpot:
    name = "hubspot"

    def __init__(self, token: str | None = None, session: requests.Session | None = None, max_retries: int = 4):
        token = token or os.environ.get("HUBSPOT_TOKEN")
        if not token:
            raise RuntimeError("HUBSPOT_TOKEN is not set")
        self.s = session or requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        self.max_retries = max_retries
        self.calls = 0

    def request(self, method: str, path: str, **kw) -> dict:
        for attempt in range(self.max_retries + 1):
            self.calls += 1
            r = self.s.request(method, BASE + path, timeout=30, **kw)
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == self.max_retries:
                    break
                wait = float(r.headers.get("Retry-After") or 2 ** attempt)
                time.sleep(min(wait, 30))
                continue
            if r.status_code >= 400:
                raise HubSpotError(r.status_code, r.text)
            return r.json() if r.content else {}
        raise HubSpotError(r.status_code, r.text)

    # ---- schema ---------------------------------------------------------------------------------------------
    def ensure_properties(self, dry_run: bool = False) -> list[str]:
        """Create the property group and any missing custom properties from config/hubspot.yaml. Never edits or
        deletes existing ones. Returns the names it created (or would create)."""
        cfg = load_yaml("hubspot")
        groups = {g["name"] for g in self.request("GET", "/crm/v3/properties/companies/groups")["results"]}
        if cfg["group"]["name"] not in groups and not dry_run:
            self.request("POST", "/crm/v3/properties/companies/groups",
                         json={"name": cfg["group"]["name"], "label": cfg["group"]["label"]})
        existing = {p["name"] for p in self.request("GET", "/crm/v3/properties/companies")["results"]}
        created = []
        for p in cfg["properties"]:
            if p["name"] in existing:
                continue
            body = {k: p[k] for k in ("name", "label", "type", "fieldType", "description", "hasUniqueValue") if k in p}
            body["groupName"] = cfg["group"]["name"]
            if "options" in p:
                body["options"] = [{"label": o.replace("_", " "), "value": o, "displayOrder": i}
                                   for i, o in enumerate(p["options"])]
            if not dry_run:
                self.request("POST", "/crm/v3/properties/companies", json=body)
            created.append(p["name"])
        return created

    # ---- companies ------------------------------------------------------------------------------------------
    def get_company_by(self, prop: str, value: str, props: list[str]) -> dict | None:
        """Direct read by a unique property. Unlike search, this sees records created a moment ago."""
        try:
            return self.request("GET", f"/crm/v3/objects/companies/{quote(value, safe='')}",
                                params={"idProperty": prop, "properties": ",".join(props)})
        except HubSpotError as e:
            if e.status == 404:
                return None
            raise

    def find_company(self, prop: str, value: str, props: list[str]) -> dict | None:
        """Search by any property. HubSpot's search index lags writes by a few seconds, so this is only a fallback
        for records created outside the sync (e.g. a rep adding a company by hand)."""
        body = {"filterGroups": [{"filters": [{"propertyName": prop, "operator": "EQ", "value": value}]}],
                "properties": props, "limit": 2}
        res = self.request("POST", "/crm/v3/objects/companies/search", json=body)["results"]
        if len(res) > 1:
            raise HubSpotError(409, f"{len(res)} companies have {prop}={value}; merge them in HubSpot first")
        return res[0] if res else None

    def search_companies(self, filter_groups: list[list[dict]], props: list[str], max_results: int = 500) -> list[dict]:
        """All companies matching (group1 OR group2 ...), each group being ANDed filters. Pages through results."""
        out, after = [], None
        while len(out) < max_results:
            body = {"filterGroups": [{"filters": g} for g in filter_groups], "properties": props, "limit": 100}
            if after:
                body["after"] = after
            page = self.request("POST", "/crm/v3/objects/companies/search", json=body)
            out += page["results"]
            after = (page.get("paging") or {}).get("next", {}).get("after")
            if not after:
                break
        return out[:max_results]

    def create_company(self, props: dict) -> dict:
        return self.request("POST", "/crm/v3/objects/companies", json={"properties": props})

    def update_company(self, company_id: str, props: dict) -> dict:
        return self.request("PATCH", f"/crm/v3/objects/companies/{company_id}", json={"properties": props})

    # ---- notes ----------------------------------------------------------------------------------------------
    NOTE_TO_COMPANY = 190          # HubSpot-defined association type id: note -> company

    def create_note(self, company_id: str, body_html: str, when: str) -> dict:
        """A note on the company's timeline. when: ISO timestamp."""
        return self.request("POST", "/crm/v3/objects/notes", json={
            "properties": {"hs_note_body": body_html, "hs_timestamp": when},
            "associations": [{"to": {"id": company_id},
                              "types": [{"associationCategory": "HUBSPOT_DEFINED",
                                         "associationTypeId": self.NOTE_TO_COMPANY}]}]})
