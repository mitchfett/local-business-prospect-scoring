"""Analyzer result (the API's JSON shape) -> HubSpot company properties. Pure functions, no network."""
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlsplit

STATUS_MAP = {"ok": "ok", "robots_disallowed": "robots_disallowed", "timeout": "timeout",
              "skipped_social_or_marketplace": "not_restaurant_site", "needs_website": "needs_website"}
DESCRIPTION_LIMIT = 1500


def domain_of(url: str | None) -> str | None:
    """HubSpot's company domain form: host without scheme, path or www."""
    if not url:
        return None
    host = urlsplit(url if "://" in url else "https://" + url).hostname or ""
    host = host.lower().removeprefix("www.")
    return host or None


def analysis_status(status: str) -> str:
    if status in STATUS_MAP:
        return STATUS_MAP[status]
    if status.startswith(("http_", "error:")) or status == "unsafe_redirect":
        return "unreachable"
    return "error"


def ordering_text(summary: dict) -> str:
    setup, platform, apps = summary.get("ordering_setup"), summary.get("ordering_platform"), summary.get("delivery_apps")
    if setup == "direct_online_ordering":
        out = f"direct: {platform.replace(';', ', ')}" if platform else "direct: platform not identified"
    elif setup == "marketplace_only":
        out = "delivery apps only"
    elif setup == "none_found":
        out = "none found"
    else:
        out = "unclear"
    if apps and setup != "marketplace_only":
        out += f"; delivery apps: {apps.replace(';', ', ')}"
    elif apps:
        out += f" ({apps.replace(';', ', ')})"
    return out


def retention_values(summary: dict) -> str:
    """Checkbox property value: options separated by ';' (HubSpot's multi-select format)."""
    return ";".join(f"{tool}_{summary.get(key) or 'unknown'}"
                    for tool, key in (("loyalty", "loyalty"), ("email", "email_signup"), ("app", "mobile_app")))


def description(result: dict) -> str:
    """Readable summary for the standard description field: what was seen and where."""
    s = result.get("summary") or {}
    lines = [f"Analysed {result.get('final_url') or result.get('input_url')} "
             f"({len(result.get('pages_read') or [])} pages, model {result.get('scoring_model')})."]
    if s.get("locations_stated"):
        lines.append(f"Locations stated on site: {s['locations_stated']}.")
    if s.get("already_owner_customer"):
        lines.append("Site already uses Owner.")
    for key, sig in (result.get("signals") or {}).items():
        if sig.get("status") == "found" and sig.get("evidence"):
            ev = sig["evidence"][0]
            lines.append(f"- {sig.get('label', key)}: {ev.get('url')}")
    reasons = (result.get("score") or {}).get("reasons") or []
    if reasons:
        lines.append("Score reasons: " + "; ".join(reasons))
    text = "\n".join(lines)
    return text if len(text) <= DESCRIPTION_LIMIT else text[:DESCRIPTION_LIMIT - 1] + "…"


def to_properties(result: dict, now: datetime | None = None) -> dict:
    """Properties to write for one analyzer result. A failed analysis writes only status and time, so a site that
    is down this week does not wipe last week's findings."""
    now = now or datetime.now(timezone.utc)
    props = {"ra_analysis_status": analysis_status(result.get("status", "error")),
             "ra_last_analyzed": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
             "ra_model_version": result.get("scoring_model")}
    if result.get("status") != "ok":
        return props
    s = result["summary"]
    props.update({
        "ra_fit_score": s["fit_score"], "ra_tier": s["tier"], "ra_confidence": s["confidence"],
        "ra_ordering": ordering_text(s), "ra_retention_signals": retention_values(s),
        "description": description(result),
    })
    if s.get("business_email"):          # only ever add or update; a page that stops listing it does not wipe it
        props["ra_business_email"] = s["business_email"]
    return props


def changed(current: dict, new: dict) -> dict:
    """Only the properties whose value differs, so HubSpot's property history shows real changes only."""
    def norm(v):
        if v is None:
            return ""
        if isinstance(v, float) or (isinstance(v, str) and v.replace(".", "", 1).isdigit()):
            try:
                return f"{float(v):g}"
            except ValueError:
                pass
        if isinstance(v, str) and ";" in v:
            return ";".join(sorted(v.split(";")))
        return str(v)
    return {k: v for k, v in new.items() if k != "ra_last_analyzed" and norm(current.get(k)) != norm(v)}
