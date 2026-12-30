import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS inbox (
    inbox_id TEXT PRIMARY KEY, source TEXT, batch TEXT, row_no INTEGER, outcome TEXT, raw TEXT);
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY, customer TEXT, tier TEXT, carrier TEXT, carrier_source TEXT,
    order_date TEXT, promised_date TEXT, value_cents INTEGER, contract_cents INTEGER, status TEXT, raw TEXT);
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY, order_id TEXT, carrier TEXT, status TEXT, event_time TEXT,
    location TEXT, note TEXT, raw TEXT);
CREATE TABLE IF NOT EXISTS invoices (
    invoice_id TEXT PRIMARY KEY, order_id TEXT, carrier TEXT, kind TEXT, amount TEXT, currency TEXT,
    usd_cents INTEGER, invoice_date TEXT, raw TEXT);
CREATE TABLE IF NOT EXISTS quarantine (
    quarantine_id TEXT PRIMARY KEY, source TEXT, batch TEXT, row_no INTEGER, record_key TEXT,
    order_id TEXT, reason TEXT, raw TEXT, state TEXT DEFAULT 'waiting');
CREATE TABLE IF NOT EXISTS column_names (
    source TEXT, theirs TEXT, ours TEXT, PRIMARY KEY (source, theirs));
CREATE TABLE IF NOT EXISTS exceptions (
    exception_id TEXT PRIMARY KEY, type TEXT, subtype TEXT, order_id TEXT, invoice_id TEXT,
    carrier TEXT, tier TEXT, customer TEXT, impact_cents INTEGER, detail TEXT, state TEXT DEFAULT 'Open');
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, who TEXT, action TEXT, new_state TEXT,
    exception_id TEXT, order_id TEXT, impact_cents INTEGER, note TEXT);

CREATE VIEW IF NOT EXISTS open_exceptions AS SELECT * FROM exceptions WHERE state != 'Resolved';

CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'the audit log cannot be changed'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
    BEGIN SELECT RAISE(ABORT, 'the audit log cannot be changed'); END;

CREATE INDEX IF NOT EXISTS events_by_order ON events (order_id, event_time);
CREATE INDEX IF NOT EXISTS invoices_by_order ON invoices (order_id);
"""


def connect(path):
    con = sqlite3.connect(path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con
