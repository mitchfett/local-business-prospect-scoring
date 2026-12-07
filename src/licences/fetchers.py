"""Fetchers for municipal open-data platforms (ArcGIS REST, Opendatasoft, Socrata and CKAN).

Each fetcher returns a list of plain attribute dicts, exactly as the source publishes them.
Mapping to the project schema happens in adapters.py so fetchers stay source-agnostic.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from ..common.http import PoliteSession


class SourceError(RuntimeError):
    pass


_ROW_ID_FIELDS = {"OBJECTID", "ObjectId", "FID"}


def fetch_arcgis(session: PoliteSession, url: str, where: str, page_size: int = 2000,
                 order_field: str | None = None, max_pages: int = 50) -> list[dict]:
    """Page through an ArcGIS layer query. Removes exact duplicate rows (ArcGIS pagination can repeat rows).

    Requests point geometry in WGS84 when the layer has it; it is returned as '_lat' / '_lon'.
    """
    rows: list[dict] = []
    seen: set[str] = set()
    offset = 0
    for _page in range(max_pages):
        params = {
            "where": where, "outFields": "*", "f": "json", "outSR": 4326,
            "returnGeometry": "true", "resultOffset": offset, "resultRecordCount": page_size,
        }
        if order_field:
            params["orderByFields"] = order_field
        resp = session.get(url.rstrip("/") + "/query", params=params)
        if resp.status_code != 200:
            raise SourceError(f"HTTP {resp.status_code} from {url}")
        data = resp.json()
        if "error" in data:
            raise SourceError(f"ArcGIS error from {url}: {data['error']}")
        feats = data.get("features", [])

        for f in feats:
            attrs = dict(f.get("attributes", {}))
            lat, lon = _point(f.get("geometry"))
            if lat is not None:
                attrs["_lat"], attrs["_lon"] = lat, lon
            # Ignore internal row ids: Coquitlam's layer repeats each licence ~33 times with only OBJECTID differing.
            k = json.dumps({a: v for a, v in attrs.items() if a not in _ROW_ID_FIELDS}, sort_keys=True, default=str)
            if k not in seen:
                seen.add(k)
                rows.append(attrs)

        if not feats or (not data.get("exceededTransferLimit") and len(feats) < page_size):
            break
        # Note: do not stop on a page with no new rows. Coquitlam's repeats are spread through the layer,
        # so a page of repeats can be followed by pages with new licences. max_pages is the safety stop.
        offset += len(feats)
    else:
        raise SourceError(f"{url}: stopped after {max_pages} pages; pagination may be broken")
    return rows


def fetch_opendatasoft(session: PoliteSession, url: str, where: str) -> list[dict]:
    """Opendatasoft v2.1 export endpoint (returns the full filtered dataset as one JSON array)."""
    resp = session.get(url, params={"where": where})
    if resp.status_code != 200:
        raise SourceError(f"HTTP {resp.status_code} from {url}")
    rows = resp.json()
    for r in rows:
        gp = r.get("geo_point_2d") or {}
        if isinstance(gp, dict) and gp.get("lat") is not None:
            r["_lat"], r["_lon"] = gp["lat"], gp["lon"]
        r.pop("geom", None)  # large geometry blob; the point is enough
    return _dedupe(rows)


def fetch_socrata(session: PoliteSession, url: str, where: str, fields: list[str], date_field: str,
                  recent_days: int, page_size: int = 5000, max_pages: int = 20) -> list[dict]:
    """Socrata SODA endpoint (Calgary, Edmonton). Asks only for the mapped fields and for licences dated in the
    last recent_days, so a large city stays a small download."""
    floor = (date.today() - timedelta(days=recent_days)).isoformat()
    rows: list[dict] = []
    for page in range(max_pages):
        params = {"$select": ",".join(fields), "$where": f"({where}) AND {date_field} >= '{floor}'",
                  "$order": f"{date_field} DESC", "$limit": page_size, "$offset": page * page_size}
        resp = session.get(url, params=params)
        if resp.status_code != 200:
            raise SourceError(f"HTTP {resp.status_code} from {url}: {resp.text[:200]}")
        batch = resp.json()
        rows += batch
        if len(batch) < page_size:
            return _dedupe(rows)
    raise SourceError(f"{url}: stopped after {max_pages} pages")


def fetch_ckan(session: PoliteSession, url: str, resource_id: str, filters: dict, fields: list[str], date_field: str,
               recent_days: int, skip_if: str | None = None, page_size: int = 1000, max_pages: int = 30) -> list[dict]:
    """CKAN datastore (Toronto). Sorted newest first and paged until rows are older than recent_days. Only the
    mapped fields are requested: Toronto's table also holds owner names and phone numbers, which are never read.
    skip_if: a field that marks a row as no longer active (e.g. a cancel date)."""
    floor = (date.today() - timedelta(days=recent_days)).isoformat()
    want = list(dict.fromkeys(fields + ([skip_if] if skip_if else [])))
    rows: list[dict] = []
    for page in range(max_pages):
        resp = session.get(url, params={"id": resource_id, "filters": json.dumps(filters), "fields": ",".join(want),
                                        "sort": f"{date_field} desc", "limit": page_size, "offset": page * page_size})
        if resp.status_code != 200:
            raise SourceError(f"HTTP {resp.status_code} from {url}")
        batch = resp.json()["result"]["records"]
        for r in batch:
            r.pop("_id", None)
        fresh = [r for r in batch if (r.get(date_field) or "") >= floor]
        rows += [r for r in fresh if not (skip_if and r.get(skip_if))]
        if len(fresh) < len(batch) or len(batch) < page_size:
            return _dedupe(rows)
    raise SourceError(f"{url}: stopped after {max_pages} pages")


def _point(geom) -> tuple[float | None, float | None]:
    if not geom:
        return None, None
    if "x" in geom and "y" in geom:
        return geom["y"], geom["x"]
    rings = geom.get("rings")
    if rings and rings[0]:  # polygon: crude centroid of the outer ring is enough for mapping
        pts = rings[0]
        return sum(p[1] for p in pts) / len(pts), sum(p[0] for p in pts) / len(pts)
    return None, None


def _dedupe(rows: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in rows:
        k = json.dumps(r, sort_keys=True, default=str)
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out
