"""Opens the SQLite database and creates its tables."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app import config

SCHEMA = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")


@contextmanager
def connect(path=None):
    """Open a connection, save on success, undo on error, and always close."""
    conn = sqlite3.connect(path or config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row            # read columns by name
    conn.execute("PRAGMA foreign_keys = ON")  # SQLite leaves this off by default
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def create_tables(path=None):
    """Create any missing tables. Existing data is left alone."""
    with connect(path) as conn:
        conn.executescript(SCHEMA)


def now():
    """The real current time in UTC, for logs. Policy dates use BUSINESS_DATE instead."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(conn, order_id, event, **detail):
    """Record what happened, so every action can be traced later."""
    conn.execute(
        "INSERT INTO action_log (order_id, event, detail_json, created_at) VALUES (?, ?, ?, ?)",
        (order_id, event, json.dumps(detail), now()),
    )


def escalate(conn, order_id, category, summary):
    """Open a ticket for a human, unless the same one is already open."""
    found = conn.execute(
        "SELECT id FROM escalations WHERE order_id IS ? AND category = ? AND summary = ? "
        "AND status = 'open'", (order_id, category, summary),
    ).fetchone()
    if found:
        return found["id"]
    cursor = conn.execute(
        "INSERT INTO escalations (order_id, category, summary, created_at) VALUES (?, ?, ?, ?)",
        (order_id, category, summary, now()),
    )
    log(conn, order_id, "escalated", category=category, summary=summary)
    return cursor.lastrowid
