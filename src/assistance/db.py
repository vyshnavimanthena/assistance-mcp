"""SQLite connection, schema and the transaction helper.

Money columns are INTEGER cents (R5). Fund totals are never stored: they are
calculated from the requests table (R6).
"""

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "assistance.db"
BUSY_TIMEOUT_SECONDS = 5

SCHEMA = """
CREATE TABLE nonprofits (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE staff (
    id           TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL REFERENCES nonprofits(id),
    name         TEXT NOT NULL,
    role         TEXT NOT NULL CHECK (role IN ('CASE_WORKER', 'PROGRAM_MANAGER', 'FINANCE'))
);

CREATE TABLE participants (
    id           TEXT PRIMARY KEY,
    nonprofit_id TEXT NOT NULL REFERENCES nonprofits(id),
    name         TEXT NOT NULL
);

CREATE TABLE funds (
    id               TEXT PRIMARY KEY,
    nonprofit_id     TEXT NOT NULL REFERENCES nonprofits(id),
    name             TEXT NOT NULL,
    allocation_cents INTEGER NOT NULL CHECK (allocation_cents > 0)
);

CREATE TABLE requests (
    id                TEXT PRIMARY KEY,
    nonprofit_id      TEXT NOT NULL REFERENCES nonprofits(id),
    participant_id    TEXT NOT NULL REFERENCES participants(id),
    fund_id           TEXT NOT NULL REFERENCES funds(id),
    amount_cents      INTEGER NOT NULL CHECK (amount_cents > 0),
    purpose           TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'PAID')),
    client_request_id TEXT,
    created_by        TEXT NOT NULL REFERENCES staff(id),
    created_at        TEXT NOT NULL,
    decided_by        TEXT REFERENCES staff(id),
    decided_at        TEXT,
    decision_reason   TEXT,
    paid_by           TEXT REFERENCES staff(id),
    paid_at           TEXT,
    UNIQUE (created_by, client_request_id)
);

CREATE INDEX requests_by_fund ON requests (fund_id, status);
CREATE INDEX requests_by_nonprofit ON requests (nonprofit_id, status);
"""


def db_path() -> Path:
    """The database file: ASSIST_DB_PATH if set, otherwise data/assistance.db."""
    return Path(os.environ.get("ASSIST_DB_PATH") or DEFAULT_DB_PATH)


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    """Open a connection in autocommit mode; writes use `immediate_transaction`."""
    conn = sqlite3.connect(
        path or db_path(),
        timeout=BUSY_TIMEOUT_SECONDS,  # a second writer waits up to 5 s for the lock
        isolation_level=None,  # we issue BEGIN / COMMIT ourselves
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def immediate_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """One atomic unit of work (R8, R15).

    BEGIN IMMEDIATE takes SQLite's write lock *before* anything is read, so a
    competing writer in another connection or process waits until we commit
    and then sees our changes. Any exception rolls everything back.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
