-- STRICT makes SQLite reject values of the wrong type.
-- Dates are text in YYYY-MM-DD form. Money is whole paise.

CREATE TABLE IF NOT EXISTS accounts (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    email       TEXT NOT NULL UNIQUE,
    tier        TEXT NOT NULL CHECK (tier IN ('standard', 'gold', 'enterprise')),
    region      TEXT NOT NULL CHECK (region IN ('IN', 'EU', 'US')),
    fraud_flag  INTEGER NOT NULL DEFAULT 0 CHECK (fraud_flag IN (0, 1))
) STRICT;

CREATE TABLE IF NOT EXISTS orders (
    id                  TEXT PRIMARY KEY,
    account_id          TEXT NOT NULL REFERENCES accounts(id),
    item_name           TEXT NOT NULL,
    item_price_paise    INTEGER NOT NULL CHECK (item_price_paise > 0),
    shipping_fee_paise  INTEGER NOT NULL CHECK (shipping_fee_paise >= 0),
    payment_method      TEXT NOT NULL CHECK (payment_method IN ('card', 'upi')),
    final_sale          INTEGER NOT NULL DEFAULT 0 CHECK (final_sale IN (0, 1)),
    defect_status       TEXT NOT NULL DEFAULT 'none'
                        CHECK (defect_status IN ('none', 'reported', 'confirmed')),
    ordered_on          TEXT NOT NULL,
    customer_notes      TEXT NOT NULL DEFAULT ''      -- untrusted text
) STRICT;

CREATE TABLE IF NOT EXISTS shipments (
    id             TEXT PRIMARY KEY,
    order_id       TEXT NOT NULL UNIQUE REFERENCES orders(id),
    method         TEXT NOT NULL CHECK (method IN ('standard', 'express')),
    status         TEXT NOT NULL
                   CHECK (status IN ('pending', 'in_transit', 'delivered', 'cancelled')),
    dispatched_on  TEXT,
    promised_on    TEXT,
    delivered_on   TEXT,
    carrier_notes  TEXT NOT NULL DEFAULT '',          -- untrusted text
    -- A delivery date exists exactly when the shipment is delivered.
    CHECK ((status = 'delivered') = (delivered_on IS NOT NULL)),
    CHECK (status <> 'in_transit' OR dispatched_on IS NOT NULL)
) STRICT;

-- A proposed action waiting for a human click.
CREATE TABLE IF NOT EXISTS approvals (
    id               TEXT PRIMARY KEY,
    order_id         TEXT NOT NULL REFERENCES orders(id),
    action           TEXT NOT NULL CHECK (action IN ('refund', 'cancel_and_refund')),
    reason           TEXT NOT NULL,
    amount_paise     INTEGER NOT NULL CHECK (amount_paise > 0),
    rules_json       TEXT NOT NULL,
    idempotency_key  TEXT NOT NULL UNIQUE,
    status           TEXT NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'approved', 'rejected', 'expired')),
    created_at       TEXT NOT NULL,
    decided_at       TEXT
) STRICT;

-- An order can have only one proposal waiting at a time.
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_approval_per_order
    ON approvals(order_id) WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS refunds (
    id               TEXT PRIMARY KEY,
    order_id         TEXT NOT NULL UNIQUE REFERENCES orders(id),  -- one refund per order
    approval_id      TEXT REFERENCES approvals(id),               -- empty for past refunds
    amount_paise     INTEGER NOT NULL CHECK (amount_paise > 0),
    reason           TEXT NOT NULL,
    idempotency_key  TEXT NOT NULL UNIQUE,                        -- one refund per click
    status           TEXT NOT NULL
                     CHECK (status IN ('processing', 'succeeded', 'failed', 'unknown')),
    refunded_on      TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS escalations (
    id          INTEGER PRIMARY KEY,
    order_id    TEXT REFERENCES orders(id),                       -- empty for general questions
    category    TEXT NOT NULL,
    summary     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_at  TEXT NOT NULL
) STRICT;

-- One row per chat. approval_id is the refund this chat is waiting on.
CREATE TABLE IF NOT EXISTS sessions (
    id           TEXT PRIMARY KEY,
    approval_id  TEXT REFERENCES approvals(id),
    created_at   TEXT NOT NULL
) STRICT;

-- The chat memory: every message the model needs to see again.
CREATE TABLE IF NOT EXISTS messages (
    id            INTEGER PRIMARY KEY,
    session_id    TEXT NOT NULL REFERENCES sessions(id),
    message_json  TEXT NOT NULL
) STRICT;

-- One row per user message, with what the agent did, how long it took and its cost.
CREATE TABLE IF NOT EXISTS turns (
    id          INTEGER PRIMARY KEY,
    session_id  TEXT NOT NULL REFERENCES sessions(id),
    status      TEXT NOT NULL,
    trace_json  TEXT NOT NULL,
    tokens_in   INTEGER NOT NULL,
    tokens_out  INTEGER NOT NULL,
    cost_usd    REAL NOT NULL,
    ms          INTEGER NOT NULL,
    created_at  TEXT NOT NULL
) STRICT;

-- Stands in for the payment provider's own records, outside our system.
CREATE TABLE IF NOT EXISTS gateway_payments (
    idempotency_key  TEXT PRIMARY KEY,
    order_id         TEXT NOT NULL,
    amount_paise     INTEGER NOT NULL CHECK (amount_paise > 0),
    paid_at          TEXT NOT NULL
) STRICT;

-- Payments the provider has blocked, so they can never be made later.
CREATE TABLE IF NOT EXISTS gateway_voided_keys (
    idempotency_key  TEXT PRIMARY KEY
) STRICT;

CREATE TABLE IF NOT EXISTS action_log (
    id           INTEGER PRIMARY KEY,
    order_id     TEXT,
    event        TEXT NOT NULL,
    detail_json  TEXT NOT NULL,
    created_at   TEXT NOT NULL
) STRICT;
