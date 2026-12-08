"""Minimal Salesforce client: OAuth client-credentials login, retries, and field setup that is safe to re-run.

Auth: an External Client App with the client credentials flow. SF_CLIENT_ID and SF_CLIENT_SECRET are exchanged at
https://<SF_DOMAIN>/services/oauth2/token for a short-lived access token; the app's "Run As" user is who the
pipeline acts as. The token is fetched again when it expires (401).

    python -m src.gtm.salesforce --setup --dry-run   # show which fields would be created
    python -m src.gtm.salesforce --setup             # create missing Lead fields + permission set (safe to re-run)
"""
from __future__ import annotations

import argparse
import base64
import html
import os
import re
import sys
import time
from datetime import datetime, timezone
from functools import lru_cache
from urllib.parse import quote

import requests

from ..common.config import load_yaml
from .crm import CRMError

API = "v68.0"
# Pipeline property -> standard Lead field, and the standard fields' length limits.
STANDARD = {"name": "Company", "domain": "Website", "city": "City", "address": "Street", "description": "Description",
            "ra_business_email": "Email"}
STANDARD_LENGTH = {"Company": 255, "Website": 255, "City": 40, "Street": 255, "Description": 32000, "Email": 80}
# Lead requires a last name. Licence holder names can be private people and are never copied in.
NO_CONTACT = "(contact unknown)"
# The REST API applies the active Lead assignment rule to creates AND updates unless told otherwise.
ROUTE, NO_ROUTE = {"Sforce-Auto-Assign": "TRUE"}, {"Sforce-Auto-Assign": "FALSE"}


class SalesforceError(CRMError):
    def __init__(self, status: int, body: str):
        super().__init__("Salesforce", status, body)


@lru_cache(maxsize=1)
def field_map() -> tuple[dict, dict]:
    """(pipeline property -> Salesforce field, Salesforce field -> config entry) from config/salesforce.yaml."""
    fields, conf = dict(STANDARD), {}
    for f in load_yaml("salesforce")["fields"]:
        api = f"{f['name']}__c"
        fields[f["name"].lower()] = api
        conf[api] = f
    return fields, conf


def to_sf(props: dict) -> dict:
    """Pipeline properties -> Lead fields. Empty strings clear a field; text is cut to the field's length."""
    fields, conf = field_map()
    out = {}
    for k, v in props.items():
        if k not in fields:
            raise ValueError(f"no Salesforce field for property {k!r}: add it to config/salesforce.yaml")
        api = fields[k]
        if v == "":
            v = None
        limit = STANDARD_LENGTH.get(api) or (conf.get(api, {}).get("length") if conf.get(api, {}).get("type") in
                                             ("Text", "LongTextArea") else None)
        if isinstance(v, str) and limit:
            v = v[:limit]
        out[api] = v
    return out


def from_sf(rec: dict, props: list[str]) -> dict:
    fields, _ = field_map()
    return {"id": rec["Id"], "properties": {p: rec.get(fields[p]) for p in props}}


def html_to_text(body: str) -> str:
    """The brief's simple HTML as readable plain text (classic Notes don't render HTML)."""
    body = re.sub(r"<li>", "- ", body)
    body = re.sub(r"</(p|li|h\d|ul|ol)>|<br\s*/?>", "\n", body)
    body = re.sub(r"<sup>\[(\d+)\]</sup>", r" [\1]", body)
    text = html.unescape(re.sub(r"<[^>]+>", "", body))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def soql_value(api: str, value) -> str:
    """A literal for SOQL. Datetime filters arrive as epoch milliseconds (HubSpot style) and are converted."""
    kind = field_map()[1].get(api, {}).get("type")
    if kind == "DateTime" and str(value).isdigit():
        return datetime.fromtimestamp(int(value) / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if kind == "Date":
        return str(value)[:10]
    if kind == "Number":
        return str(float(value))
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def soql_where(groups: list[list[dict]]) -> str:
    fields, _ = field_map()
    ops = {"EQ": "=", "NEQ": "!=", "LT": "<", "GT": ">", "LTE": "<=", "GTE": ">="}

    def cond(f: dict) -> str:
        api, op = fields[f["propertyName"]], f["operator"]
        if op == "HAS_PROPERTY":
            return f"{api} != null"
        if op == "NOT_HAS_PROPERTY":
            return f"{api} = null"
        if op not in ops:
            raise ValueError(f"filter operator {op} is not supported for Salesforce")
        return f"{api} {ops[op]} {soql_value(api, f['value'])}"
    return " OR ".join("(" + " AND ".join(cond(f) for f in g) + ")" for g in groups)


class Salesforce:
    """Restaurants are Leads. Implements the CRM interface in src/gtm/crm.py."""
    name = "salesforce"

    def __init__(self, domain: str | None = None, client_id: str | None = None, client_secret: str | None = None,
                 session: requests.Session | None = None, max_retries: int = 3):
        self.domain = (domain or os.environ.get("SF_DOMAIN", "")).replace("https://", "").strip("/")
        self.client_id = client_id or os.environ.get("SF_CLIENT_ID")
        self.client_secret = client_secret or os.environ.get("SF_CLIENT_SECRET")
        if not (self.domain and self.client_id and self.client_secret):
            raise RuntimeError("SF_DOMAIN, SF_CLIENT_ID and SF_CLIENT_SECRET must be set")
        self.s = session or requests.Session()
        self.max_retries = max_retries
        self.token = self.instance = self.user_id = None
        self.calls = 0

    # ---- auth -----------------------------------------------------------------------------------------------
    def login(self) -> None:
        r = self.s.post(f"https://{self.domain}/services/oauth2/token", timeout=30, data={
            "grant_type": "client_credentials", "client_id": self.client_id, "client_secret": self.client_secret})
        if r.status_code != 200:
            raise SalesforceError(r.status_code, r.text)
        j = r.json()
        self.token, self.instance = j["access_token"], j["instance_url"].rstrip("/")
        self.user_id = (j.get("id") or "").rstrip("/").rsplit("/", 1)[-1] or None   # identity URL ends in user id

    def request(self, method: str, path: str, headers: dict | None = None, **kw) -> dict:
        if not self.token:
            self.login()
        relogged = False
        for attempt in range(self.max_retries + 1):
            self.calls += 1
            r = self.s.request(method, self.instance + path, timeout=60,
                               headers={**(headers or {}), "Authorization": f"Bearer {self.token}"}, **kw)
            if r.status_code == 401 and not relogged:          # token expired: get a new one once
                self.login()
                relogged = True
                continue
            if r.status_code >= 500:
                if attempt == self.max_retries:
                    break
                time.sleep(2 ** attempt)
                continue
            if r.status_code >= 400:
                status = r.status_code
                if "DUPLICATE_VALUE" in r.text or "DUPLICATE_EXTERNAL_ID" in r.text:
                    status = 409
                elif "INSUFFICIENT_ACCESS" in r.text:
                    status = 403
                raise SalesforceError(status, r.text)
            return r.json() if r.content else {}
        raise SalesforceError(r.status_code, r.text)

    def query(self, soql: str, tooling: bool = False) -> list[dict]:
        path = f"/services/data/{API}/{'tooling/' if tooling else ''}query"
        out = self.request("GET", path, params={"q": soql})
        rows = out.get("records", [])
        while out.get("nextRecordsUrl"):
            out = self.request("GET", out["nextRecordsUrl"])
            rows += out.get("records", [])
        return rows

    # ---- companies (Leads) ------------------------------------------------------------------------------------
    def _select(self, props: list[str], where: str, limit: int) -> list[dict]:
        fields, _ = field_map()
        cols = ", ".join(dict.fromkeys(["Id"] + [fields[p] for p in props]))
        return [from_sf(r, props) for r in self.query(f"SELECT {cols} FROM Lead WHERE {where} LIMIT {limit}")]

    def get_company_by(self, prop: str, value: str, props: list[str]) -> dict | None:
        """SOQL reads the database directly, so (unlike HubSpot search) it sees records created a moment ago."""
        return self.find_company(prop, value, props)

    def find_company(self, prop: str, value: str, props: list[str]) -> dict | None:
        api = field_map()[0][prop]
        rows = self._select(props, f"{api} = {soql_value(api, value)}", 2)
        if len(rows) > 1:
            raise SalesforceError(409, f"{len(rows)} Leads have {api}={value}; merge them in Salesforce first")
        return rows[0] if rows else None

    def search_companies(self, filter_groups: list[list[dict]], props: list[str], max_results: int = 500) -> list[dict]:
        return self._select(props, soql_where(filter_groups), max_results)

    def create_company(self, props: dict) -> dict:
        body = to_sf(props)
        body.setdefault("LastName", NO_CONTACT)
        return self.request("POST", f"/services/data/{API}/sobjects/Lead", json=body, headers=ROUTE)

    def update_company(self, company_id: str, props: dict) -> dict:
        """Updates never re-run the assignment rule: a weekly refresh must not take a Lead away from its rep."""
        return self.request("PATCH", f"/services/data/{API}/sobjects/Lead/{quote(company_id)}", json=to_sf(props),
                            headers=NO_ROUTE)

    enhanced_notes: bool | None = None       # learned on first use

    def create_note(self, company_id: str, body_html: str, when: str) -> dict:
        """A note on the Lead. Uses enhanced Notes (ContentNote, rich text) when the org has them switched on
        (Setup > Notes Settings), otherwise a classic Note with the brief as plain text."""
        title = f"Account brief {when[:10]}"
        if self.enhanced_notes is not False:
            body = body_html.replace("<sup>", "").replace("</sup>", "")    # Notes allow only simple HTML
            try:
                note = self.request("POST", f"/services/data/{API}/sobjects/ContentNote", json={
                    "Title": title, "Content": base64.b64encode(body.encode()).decode()})
                self.enhanced_notes = True
            except SalesforceError as e:
                if e.status != 404:
                    raise
                self.enhanced_notes = False
            else:
                self.request("POST", f"/services/data/{API}/sobjects/ContentDocumentLink", json={
                    "ContentDocumentId": note["id"], "LinkedEntityId": company_id, "ShareType": "V"})
                return note
        return self.request("POST", f"/services/data/{API}/sobjects/Note", json={
            "ParentId": company_id, "Title": title, "Body": html_to_text(body_html)[:32000]})

    # ---- schema ---------------------------------------------------------------------------------------------
    def ensure_fields(self, dry_run: bool = False) -> list[str]:
        """Create any missing custom fields from config/salesforce.yaml via the Tooling API. Never edits or deletes
        existing ones. Returns the API names it created (or would create)."""
        cfg = load_yaml("salesforce")
        obj = cfg["object"]
        existing = {r["DeveloperName"] for r in self.query(
            f"SELECT DeveloperName FROM CustomField WHERE TableEnumOrId = '{obj}'", tooling=True)}
        created = []
        for f in cfg["fields"]:
            if f["name"] in existing:
                continue
            if not dry_run:
                self.request("POST", f"/services/data/{API}/tooling/sobjects/CustomField",
                             json={"FullName": f"{obj}.{f['name']}__c", "Metadata": field_metadata(f)})
            created.append(f"{f['name']}__c")
        return created

    def ensure_access(self, dry_run: bool = False) -> dict:
        """Permission set granting read + edit on every configured field, assigned to the Run As user. New custom
        fields are invisible to everyone (API included) until field-level security grants them."""
        cfg = load_yaml("salesforce")
        obj, ps = cfg["object"], cfg["permission_set"]
        found = self.query(f"SELECT Id FROM PermissionSet WHERE Name = '{ps['name']}'")
        out = {"permission_set": "exists" if found else "created", "fields_granted": 0, "assigned": False}
        if dry_run:
            return out
        ps_id = found[0]["Id"] if found else self.request(
            "POST", f"/services/data/{API}/sobjects/PermissionSet",
            json={"Name": ps["name"], "Label": ps["label"], "Description": ps["description"]})["id"]
        granted = {r["Field"] for r in self.query(
            f"SELECT Field FROM FieldPermissions WHERE ParentId = '{ps_id}' AND SobjectType = '{obj}'")}
        for f in cfg["fields"]:
            name = f"{obj}.{f['name']}__c"
            if name in granted:
                continue
            self.request("POST", f"/services/data/{API}/sobjects/FieldPermissions", json={
                "ParentId": ps_id, "SobjectType": obj, "Field": name, "PermissionsRead": True,
                "PermissionsEdit": True})
            out["fields_granted"] += 1
        if self.user_id and not self.query(f"SELECT Id FROM PermissionSetAssignment WHERE PermissionSetId = "
                                           f"'{ps_id}' AND AssigneeId = '{self.user_id}'"):
            self.request("POST", f"/services/data/{API}/sobjects/PermissionSetAssignment",
                         json={"PermissionSetId": ps_id, "AssigneeId": self.user_id})
            out["assigned"] = True
        return out


def field_metadata(f: dict) -> dict:
    """Tooling API CustomField metadata for one config entry."""
    m = {"label": f["label"], "type": f["type"]}
    if f.get("description"):
        m["description"] = m["inlineHelpText"] = f["description"][:255]
    for k in ("length", "precision", "scale", "visibleLines"):
        if k in f:
            m[k] = f[k]
    if f.get("unique"):
        m.update(unique=True, caseSensitive=False)
    if f.get("externalId"):
        m["externalId"] = True
    if "values" in f:
        m["valueSet"] = {"restricted": True, "valueSetDefinition": {"sorted": False, "value": [
            {"fullName": v, "label": v.replace("_", " "), "default": False} for v in f["values"]]}}
    return m


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--setup", action="store_true", help="create missing Lead fields and the permission set")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if not a.setup:
        ap.print_help()
        return 1
    sf = Salesforce()
    created = sf.ensure_fields(a.dry_run)
    print(("would create" if a.dry_run else "created"), len(created), "fields:", ", ".join(created) or "none")
    access = sf.ensure_access(a.dry_run)
    print("access:", access, f"({sf.calls} API calls)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
