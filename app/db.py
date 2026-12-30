"""Opens the SQLite database and creates its tables."""
import sqlite3
from contextlib import contextmanager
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
