"""Shared fixtures: a fresh seeded database per test, and fixture callers."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from assistance import db, seed, service
from assistance.identity import Caller, resolve_caller

CB_CASEWORKER = "staff_cb_caseworker"
CB_MANAGER = "staff_cb_manager"
CB_FINANCE = "staff_cb_finance"
HK_CASEWORKER = "staff_hk_caseworker"
HK_MANAGER = "staff_hk_manager"
HK_FINANCE = "staff_hk_finance"

RENT = "fund_cb_rent"  # $10,000.00
RAVI = "part_cb_ravi"
LAKSHMI = "part_cb_lakshmi"


@pytest.fixture
def db_file(tmp_path: Path) -> Path:
    return seed.reset(tmp_path / "test.db")


@pytest.fixture
def conn(db_file: Path) -> Iterator[sqlite3.Connection]:
    connection = db.connect(db_file)
    yield connection
    connection.close()


@pytest.fixture
def who(conn: sqlite3.Connection):
    """who('staff_cb_manager') -> the resolved Caller for that fixture identity."""

    def _who(staff_id: str) -> Caller:
        return resolve_caller(conn, staff_id)

    return _who


@pytest.fixture
def make_request(conn: sqlite3.Connection, who):
    """Create a PENDING request as the Community Bridge case worker."""

    def _make(amount_cents: int = 30_000, fund_id: str = RENT, participant_id: str = RAVI) -> str:
        result = service.create_request(conn, who(CB_CASEWORKER), participant_id, fund_id, amount_cents, "Rent")
        return result.request.request_id

    return _make


def snapshot(conn: sqlite3.Connection) -> list[tuple]:
    """Every request row, to prove a failed action changed nothing (R15)."""
    return [tuple(r) for r in conn.execute("SELECT * FROM requests ORDER BY id").fetchall()]
