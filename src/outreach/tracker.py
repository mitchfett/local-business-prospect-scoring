"""Private outreach tracker: one row per shop, a dated event log, and one do-not-contact list.

    python -m src.outreach.tracker import                       # load shops from data/processed/local_shops_vancouver.csv
    python -m src.outreach.tracker find "cafe ami"              # look up a shop's code
    python -m src.outreach.tracker log CODE walk_in --channel walk_in --minutes 10 --note "owner back Tuesday"
    python -m src.outreach.tracker suppress someone@shop.ca --reason "asked by phone"
    python -m src.outreach.tracker summary --by segment         # or city, area, channel-independent counts per shop

The database (database/pixel_punch.db) is git-ignored: this repository is public and the rows are real businesses.
"""
from __future__ import annotations

import argparse
import csv
import secrets
import sqlite3
import sys

from ..common.config import DATA_PROCESSED, ROOT
from ..common.db import now_iso

DB = ROOT / "database" / "pixel_punch.db"
EVENTS = ("email_sent", "bounced", "replied", "interested", "later", "not_interested", "unsubscribed", "walk_in",
          "signup", "card_live", "first_customer", "customers_20", "paid", "cancelled", "note")
SCHEMA = """
CREATE TABLE IF NOT EXISTS shops (
  code TEXT PRIMARY KEY,              -- random; goes in the link's campaign tag, so a signup can be matched
  city TEXT NOT NULL, licence TEXT NOT NULL, name TEXT NOT NULL, segment TEXT, tier TEXT, area TEXT,
  employees REAL, address TEXT, website TEXT, website_how TEXT, loyalty TEXT, ordering TEXT,
  email TEXT, email_url TEXT, email_seen_at TEXT, no_solicit_notice INTEGER,   -- consent proof
  finder_status TEXT, finder_at TEXT, message TEXT, created_at TEXT NOT NULL,
  UNIQUE (city, licence));
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, code TEXT NOT NULL REFERENCES shops(code), at TEXT NOT NULL, type TEXT NOT NULL,
  channel TEXT, message TEXT, step TEXT, note TEXT, minutes REAL, cost_cad REAL,
  external_id TEXT UNIQUE);           -- the sender's own id, so repeated syncs never double count
CREATE TABLE IF NOT EXISTS suppression (value TEXT PRIMARY KEY, reason TEXT, at TEXT NOT NULL);
"""


def connect(path=DB) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def import_shops(conn, rows: list[dict], city: str) -> int:
    """Add independent, trade-named shops. Existing rows keep their code and history."""
    n = 0
    for r in rows:
        if r["chain"] == "True" or r["has_trade_name"] != "True":
            continue
        n += conn.execute(
            "INSERT OR IGNORE INTO shops (code, city, licence, name, segment, tier, area, employees, address, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (secrets.token_hex(4), city, r["licence"], r["name"], r["vertical"], r["tier"], r["local_area"],
             r["employees"] or None, r["address"], now_iso())).rowcount
    conn.commit()
    return n


def log(conn, code: str, type_: str, *, at=None, channel=None, message=None, step=None, note=None, minutes=None,
        cost_cad=None, external_id=None) -> bool:
    """Record one event. Returns False when external_id was already logged. An unsubscribe also suppresses."""
    if type_ not in EVENTS:
        raise ValueError(f"unknown event {type_!r}; use one of {', '.join(EVENTS)}")
    shop = conn.execute("SELECT email FROM shops WHERE code=?", (code,)).fetchone()
    if shop is None:
        raise ValueError(f"no shop with code {code}")
    new = conn.execute(
        "INSERT INTO events (code, at, type, channel, message, step, note, minutes, cost_cad, external_id)"
        " VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT (external_id) DO NOTHING",
        (code, at or now_iso(), type_, channel, message, step, note, minutes, cost_cad, external_id)).rowcount
    if type_ == "unsubscribed":
        suppress(conn, code, "unsubscribed")
        if shop["email"]:
            suppress(conn, shop["email"], "unsubscribed")
    conn.commit()
    return bool(new)


def suppress(conn, value: str, reason: str) -> None:
    """value: a shop code, an email address, or a whole domain."""
    conn.execute("INSERT OR IGNORE INTO suppression VALUES (?,?,?)", (value.strip().lower(), reason, now_iso()))
    conn.commit()


def sendable(conn, segment: str | None = None) -> list[sqlite3.Row]:
    """Shops that may be emailed: published address with proof, checked for a no-solicitation notice, no loyalty
    program found, and neither shop, address nor domain on the do-not-contact list. One shop per address."""
    return conn.execute("""
        SELECT * FROM shops s WHERE email <> '' AND email_url <> '' AND email_seen_at <> '' AND no_solicit_notice = 0
          AND COALESCE(loyalty, '') <> 'found' AND (:seg IS NULL OR segment = :seg)
          AND NOT EXISTS (SELECT 1 FROM suppression x WHERE x.value IN
              (s.code, lower(s.email), substr(lower(s.email), instr(s.email, '@') + 1)))
        GROUP BY lower(email) ORDER BY code""", {"seg": segment}).fetchall()


def summary(conn, by: str = "segment") -> list[dict]:
    """Distinct shops (not events) that reached each step."""
    if by not in ("segment", "city", "area", "message"):
        raise ValueError(by)
    steps = ("email_sent", "walk_in", "replied", "interested", "signup", "customers_20", "paid", "cancelled")
    cols = ", ".join(f"COUNT(DISTINCT CASE WHEN e.type='{t}' THEN s.code END) AS {t}" for t in steps)
    return [dict(r) for r in conn.execute(
        f"SELECT s.{by} AS grp, COUNT(DISTINCT s.code) AS shops, COUNT(DISTINCT CASE WHEN s.email <> '' THEN s.code END)"
        f" AS emails, {cols} FROM shops s LEFT JOIN events e ON e.code = s.code GROUP BY s.{by} ORDER BY shops DESC")]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("import")
    sub.add_parser("find").add_argument("text")
    p = sub.add_parser("log")
    p.add_argument("code")
    p.add_argument("type", choices=EVENTS)
    p.add_argument("--channel")
    p.add_argument("--note")
    p.add_argument("--minutes", type=float)
    p.add_argument("--cost-cad", type=float)
    p = sub.add_parser("suppress")
    p.add_argument("value")
    p.add_argument("--reason", default="asked")
    sub.add_parser("summary").add_argument("--by", default="segment", choices=["segment", "city", "area", "message"])
    a = ap.parse_args(argv)
    conn = connect()
    if a.cmd == "import":
        with open(DATA_PROCESSED / "local_shops_vancouver.csv", newline="", encoding="utf-8") as f:
            print("added", import_shops(conn, list(csv.DictReader(f)), "vancouver"))
    elif a.cmd == "find":
        for r in conn.execute("SELECT * FROM shops WHERE name LIKE ? LIMIT 20", (f"%{a.text}%",)):
            print(r["code"], r["name"], "|", r["address"], "|", r["segment"])
    elif a.cmd == "log":
        log(conn, a.code, a.type, channel=a.channel, note=a.note, minutes=a.minutes, cost_cad=a.cost_cad)
        print("logged")
    elif a.cmd == "suppress":
        suppress(conn, a.value, a.reason)
        print("will not be contacted")
    else:
        for r in summary(conn, a.by):
            print(" | ".join(f"{k} {v}" for k, v in r.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
