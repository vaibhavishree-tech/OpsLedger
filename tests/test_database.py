"""Checks that the seed data is right and the database blocks bad data."""
import sqlite3
from datetime import date

import pytest

from app import config
from app.db import connect
from app.money import format_rupees, to_paise
from app.seed import reset_data


@pytest.fixture
def db(tmp_path):
    """A fresh temporary database for each test, so your real one is untouched."""
    path = tmp_path / "test.db"
    reset_data(path)
    return path


def count(path, sql):
    with connect(path) as conn:
        return conn.execute(sql).fetchone()[0]


def test_there_is_enough_data(db):
    assert count(db, "SELECT COUNT(*) FROM orders") == 40
    assert count(db, "SELECT COUNT(*) FROM shipments") == 40
    assert count(db, "SELECT COUNT(*) FROM accounts") == 14
    assert count(db, "SELECT COUNT(*) FROM refunds") == 6


@pytest.mark.parametrize("order_id, expected_day", [
    ("ORD-1001", 10), ("ORD-1002", 26), ("ORD-1003", 19), ("ORD-1004", 46),
    ("ORD-1005", 41), ("ORD-1006", 36), ("ORD-1007", 82), ("ORD-1008", 121),
    ("ORD-1009", 11), ("ORD-1012", 5), ("ORD-1013", 30), ("ORD-1014", 14),
    ("ORD-1015", 19), ("ORD-2009", 46), ("ORD-2010", 60), ("ORD-2011", 90),
    ("ORD-2012", 91), ("ORD-2013", 15),
])
def test_days_since_delivery(db, order_id, expected_day):
    delivered = count(db, f"SELECT delivered_on FROM shipments WHERE order_id = '{order_id}'")
    assert (date(2026, 12, 31) - date.fromisoformat(delivered)).days == expected_day


def test_business_date_matches_the_seed_data():
    assert config.BUSINESS_DATE == date(2026, 12, 31)


def test_dates_are_in_a_sensible_order(db):
    bad = """
        SELECT COUNT(*) FROM orders o JOIN shipments s ON s.order_id = o.id
        LEFT JOIN refunds r ON r.order_id = o.id
        WHERE s.dispatched_on < o.ordered_on OR s.delivered_on < s.dispatched_on
           OR r.refunded_on < s.delivered_on OR s.delivered_on > '2026-12-31'
    """
    assert count(db, bad) == 0


def test_same_order_cannot_be_refunded_twice(db):
    """Even with a new idempotency key, the database refuses a second refund."""
    with pytest.raises(sqlite3.IntegrityError, match="refunds.order_id"):
        with connect(db) as conn:
            conn.execute("""INSERT INTO refunds VALUES
                ('RFD-X', 'ORD-2001', NULL, 100, 'test', 'a-new-key', 'succeeded', '2026-12-31')""")


def test_same_key_cannot_be_used_twice(db):
    with pytest.raises(sqlite3.IntegrityError, match="refunds.idempotency_key"):
        with connect(db) as conn:
            conn.execute("""INSERT INTO refunds VALUES
                ('RFD-X', 'ORD-1001', NULL, 100, 'test', 'seed-2001', 'succeeded', '2026-12-31')""")


@pytest.mark.parametrize("sql", [
    "UPDATE accounts SET tier = 'platinum' WHERE id = 'ACC-01'",
    "UPDATE orders SET item_price_paise = -1 WHERE id = 'ORD-1001'",
    "UPDATE orders SET item_price_paise = 'free' WHERE id = 'ORD-1001'",
    "UPDATE orders SET account_id = 'ACC-99' WHERE id = 'ORD-1001'",
    "UPDATE shipments SET delivered_on = NULL WHERE order_id = 'ORD-1001'",
])
def test_bad_data_is_rejected(db, sql):
    with pytest.raises(sqlite3.IntegrityError):
        with connect(db) as conn:
            conn.execute(sql)


def test_reset_restores_the_demo_data(db):
    with connect(db) as conn:
        conn.execute("DELETE FROM refunds")
    reset_data(db)
    assert count(db, "SELECT COUNT(*) FROM refunds") == 6


def test_money_never_uses_floats():
    assert to_paise("999.99") == 99999
    assert format_rupees(99999) == "₹999.99"
    with pytest.raises(ValueError):
        to_paise("1.005")
