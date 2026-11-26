"""Project paths, config loading and credentials."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
DATA_RAW = ROOT / "data" / "raw"
DATA_PROCESSED = ROOT / "data" / "processed"
DB_PATH = ROOT / "database" / "prospects.db"
SCHEMA_PATH = ROOT / "sql" / "schema.sql"

load_dotenv(ROOT / ".env")


def load_yaml(name: str) -> dict:
    """Load config/<name>.yaml."""
    with open(CONFIG_DIR / f"{name}.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def google_api_key() -> str:
    """Return the Google key from .env. Never log or print the returned value."""
    key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    if not key:
        raise RuntimeError("GOOGLE_MAPS_API_KEY is not set. Add it to .env (see .env.example).")
    return key
