"""Pull restaurant licences from every configured city into licence_records.

Usage:
    python -m src.licences.run                 # all cities
    python -m src.licences.run vancouver surrey

Health checks (a lesson from the earlier scanner, where an empty Coquitlam layer went unnoticed
for three weeks): every city reports its row count, and the run flags empty results, errors, and
row counts that change by more than 30% from the previous run.
"""
from __future__ import annotations

import json
import sys
from datetime import date

from ..common.config import DATA_RAW, load_yaml
from ..common.db import connect, now_iso
from ..common.http import PoliteSession
from .adapters import map_row
from .fetchers import SourceError, fetch_arcgis, fetch_ckan, fetch_opendatasoft, fetch_socrata

UPSERT = """
INSERT INTO licence_records (record_id, city, licence_id, name, trade_name, address, postal_code, status,
    issued_date, application_date, category, naics, employees, local_area, lat, lon, source_url, first_seen, last_seen)
VALUES (:record_id, :city, :licence_id, :name, :trade_name, :address, :postal_code, :status,
    :issued_date, :application_date, :category, :naics, :employees, :local_area, :lat, :lon, :source_url, :today, :today)
ON CONFLICT(record_id) DO UPDATE SET
    name=excluded.name, trade_name=excluded.trade_name, address=excluded.address, postal_code=excluded.postal_code,
    status=excluded.status, issued_date=excluded.issued_date, application_date=excluded.application_date,
    category=excluded.category, naics=excluded.naics, employees=excluded.employees, local_area=excluded.local_area,
    lat=excluded.lat, lon=excluded.lon, last_seen=excluded.last_seen
"""


def fetch_city(session: PoliteSession, cfg: dict) -> list[dict]:
    if cfg["type"] == "arcgis":
        return fetch_arcgis(session, cfg["url"], cfg["where"], cfg.get("page_size", 2000),
                            cfg.get("order_field", "OBJECTID"))
    if cfg["type"] == "opendatasoft":
        return fetch_opendatasoft(session, cfg["url"], cfg["where"])
    fields = [f for src in cfg["field_map"].values() for f in (src if isinstance(src, list) else [src])]
    if cfg["type"] == "socrata":
        return fetch_socrata(session, cfg["url"], cfg["where"], fields, cfg["date_field"], cfg["recent_days"])
    if cfg["type"] == "ckan":
        return fetch_ckan(session, cfg["url"], cfg["resource_id"], cfg["filters"], fields, cfg["date_field"],
                          cfg["recent_days"], cfg.get("skip_if"))
    raise ValueError(f"unsupported type {cfg['type']}")


def run(cities: list[str] | None = None, conn=None, snapshot: bool = True) -> list[dict]:
    """snapshot=False skips saving raw JSON (used by the stateless CRM pipeline)."""
    sources = load_yaml("licence_sources")["sources"]
    conn = conn or connect()
    session = PoliteSession(min_interval=1.0)
    today = date.today().isoformat()
    report = []
    for city, cfg in sources.items():
        if cities and city not in cities:
            continue
        if cfg["type"] == "deferred":
            report.append({"city": city, "status": "deferred", "detail": cfg.get("reason", "")})
            continue
        prev = conn.execute("SELECT COUNT(*) FROM licence_records WHERE city=?", (city,)).fetchone()[0]
        try:
            raw = fetch_city(session, cfg)
        except (SourceError, Exception) as e:  # one city failing must not stop the run
            report.append({"city": city, "status": "ERROR", "detail": f"{type(e).__name__}: {e}"})
            continue
        if snapshot:
            snap = DATA_RAW / "licences" / f"{city}-{today}.json"
            snap.parent.mkdir(parents=True, exist_ok=True)
            snap.write_text(json.dumps(raw, default=str), encoding="utf-8")

        rows = [map_row(city, cfg, r) for r in raw]
        before_ids = {r[0] for r in conn.execute("SELECT record_id FROM licence_records WHERE city=?", (city,))}
        for r in rows:
            conn.execute(UPSERT, {**r, "city": city, "source_url": cfg["url"], "today": today})
        conn.commit()
        ids = {r["record_id"] for r in rows}
        new = len(ids - before_ids)
        status, detail = "ok", ""
        if not ids:
            status, detail = "WARN", "empty result: check whether the layer or filter has changed"
        elif prev and abs(len(ids) - prev) / prev > 0.30:
            status, detail = "WARN", f"record count moved >30% (previous {prev})"
        report.append({"city": city, "status": status, "rows": len(ids), "new_this_run": new if prev else "baseline",
                       "dated": cfg.get("dated"), "detail": detail})
    return report


def main(argv: list[str]) -> None:
    report = run(argv or None)
    print(f"Licence run {now_iso()}")
    for r in report:
        line = f"  {r['city']:<18} {r['status']:<8}"
        if "rows" in r:
            line += f" rows={r['rows']:<6} new={r['new_this_run']!s:<9} dated={r['dated']}"
        if r.get("detail"):
            line += f"  {r['detail']}"
        print(line)


if __name__ == "__main__":
    main(sys.argv[1:])
