"""Google data retention: delete cached Places content older than 30 days.

Place IDs (google_places) are exempt and kept. Run before any analysis or export:
    python -m src.common.retention
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .db import connect

MAX_AGE_DAYS = 30


def purge(conn, max_age_days: int = MAX_AGE_DAYS) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).replace(microsecond=0).isoformat()
    cur = conn.execute("DELETE FROM google_cache WHERE fetched_at < ?", (cutoff,))
    conn.commit()
    return cur.rowcount


if __name__ == "__main__":
    n = purge(connect())
    print(f"purged {n} cached Google rows older than {MAX_AGE_DAYS} days")
