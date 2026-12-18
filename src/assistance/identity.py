"""Who is calling (R11).

The caller's staff ID comes only from the server's own environment, set by
whoever launches the server. It is looked up in the staff table to find the
role and nonprofit. No tool argument can change it (R14).
"""

import os
import sqlite3
from dataclasses import dataclass

from .errors import UNAUTHENTICATED, AppError

STAFF_ID_ENV = "ASSIST_STAFF_ID"


@dataclass(frozen=True)
class Caller:
    staff_id: str
    name: str
    role: str
    nonprofit_id: str


def resolve_caller(conn: sqlite3.Connection, staff_id: str | None) -> Caller:
    if not staff_id or not staff_id.strip():
        raise AppError(UNAUTHENTICATED, f"No caller identity. Set {STAFF_ID_ENV} when launching the server.")
    row = conn.execute(
        "SELECT id, name, role, nonprofit_id FROM staff WHERE id = ?", (staff_id.strip(),)
    ).fetchone()
    if row is None:
        raise AppError(UNAUTHENTICATED, "Unknown caller identity.")
    return Caller(staff_id=row["id"], name=row["name"], role=row["role"], nonprofit_id=row["nonprofit_id"])


def current_caller(conn: sqlite3.Connection) -> Caller:
    """Resolve the identity this server process was launched with."""
    return resolve_caller(conn, os.environ.get(STAFF_ID_ENV))
