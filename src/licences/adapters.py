"""Map each city's raw licence rows onto the project's licence_records schema."""
from __future__ import annotations

from ..common.normalize import join_address, norm_address, norm_name, to_iso_date

DATE_FIELDS = {"issued_date", "application_date"}
COLUMNS = ("licence_id", "name", "trade_name", "address", "postal_code", "status", "issued_date",
           "application_date", "category", "naics", "employees", "local_area", "lat", "lon")


def map_row(city: str, cfg: dict, raw: dict) -> dict:
    """Return a dict with every licence_records column (minus bookkeeping fields) plus record_id."""
    fm = cfg.get("field_map", {})
    out: dict = {c: None for c in COLUMNS}
    for col, src in fm.items():
        if col not in out:
            continue
        if isinstance(src, list):
            out[col] = join_address(*(raw.get(s) for s in src)) or None
        else:
            val = raw.get(src)
            out[col] = to_iso_date(val) if col in DATE_FIELDS else _clean(val)
    if out["lat"] is None and raw.get("_lat") is not None:
        out["lat"], out["lon"] = raw["_lat"], raw["_lon"]
    for c in ("lat", "lon"):
        try:
            out[c] = float(out[c]) if out[c] not in (None, "") else None
        except (TypeError, ValueError):
            out[c] = None
    out["record_id"] = f"{city}:{_stable_key(cfg, raw, out)}"
    return out


def _stable_key(cfg: dict, raw: dict, mapped: dict) -> str:
    """Licence number when the city has one; otherwise normalised name + address.

    Using the normalised address (not the raw string) reduces false 'new' rows caused by
    formatting edits, a known problem with the earlier snapshot approach.
    """
    if mapped.get("licence_id"):
        return str(mapped["licence_id"]).strip()
    name = norm_name(mapped.get("trade_name") or mapped.get("name"))
    addr = norm_address(mapped.get("address")) or (mapped.get("address") or "").lower().strip()
    return f"{name}|{addr}"


def _clean(v):
    if v is None:
        return None
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v
