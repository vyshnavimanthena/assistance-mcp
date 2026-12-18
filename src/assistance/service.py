"""Business rules. Imports nothing from MCP, so every rule is testable on its own.

Every public function follows the same order (SPEC section 5):
authorize the role -> validate inputs -> load within the caller's nonprofit
-> apply the rule inside one transaction.
"""

import secrets
import sqlite3
from datetime import UTC, datetime

from . import db
from .errors import INSUFFICIENT_FUNDS, INVALID_TRANSITION, NOT_FOUND, VALIDATION_ERROR, AppError
from .identity import Caller
from .models import (
    ActionResult,
    FundList,
    FundSummary,
    Participant,
    ParticipantList,
    Request,
    RequestList,
    cents_to_display,
)
from .permissions import authorize

PENDING, APPROVED, REJECTED, PAID = "PENDING", "APPROVED", "REJECTED", "PAID"
STATUSES = (PENDING, APPROVED, REJECTED, PAID)

MAX_AMOUNT_CENTS = 1_000_000_000  # sanity cap: $10,000,000.00
MAX_TEXT = 500
MAX_CLIENT_REQUEST_ID = 100


# ---------------------------------------------------------------- validation (R5, R15)


def _require_id(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise AppError(VALIDATION_ERROR, f"{field} must be a non-empty string.")
    return value.strip()


def _require_amount(value: object) -> int:
    # bool is a subclass of int in Python, so exclude it explicitly.
    if isinstance(value, bool) or not isinstance(value, int):
        raise AppError(VALIDATION_ERROR, "amount_cents must be a whole number of cents, e.g. 30000 for $300.00.")
    if value < 1:
        raise AppError(VALIDATION_ERROR, "amount_cents must be at least 1.")
    if value > MAX_AMOUNT_CENTS:
        raise AppError(VALIDATION_ERROR, f"amount_cents must be at most {MAX_AMOUNT_CENTS}.")
    return value


def _require_text(value: object, field: str, *, required: bool, max_len: int = MAX_TEXT) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str):
        raise AppError(VALIDATION_ERROR, f"{field} must be text.")
    text = value.strip()
    if required and not text:
        raise AppError(VALIDATION_ERROR, f"{field} must not be empty.")
    if len(text) > max_len:
        raise AppError(VALIDATION_ERROR, f"{field} must be at most {max_len} characters.")
    return text or None


def _require_status(value: object) -> str | None:
    if value is None:
        return None
    if value not in STATUSES:
        raise AppError(VALIDATION_ERROR, f"status must be one of {', '.join(STATUSES)}.")
    return value  # type: ignore[return-value]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ---------------------------------------------------------------- loading (R6, R13)


def _fund_figures(conn: sqlite3.Connection, fund_id: str) -> FundSummary:
    """Committed, paid and available, calculated from the requests table (R6)."""
    row = conn.execute(
        """
        SELECT f.id, f.name, f.allocation_cents,
               COALESCE(SUM(CASE WHEN r.status = 'APPROVED' THEN r.amount_cents END), 0) AS committed,
               COALESCE(SUM(CASE WHEN r.status = 'PAID' THEN r.amount_cents END), 0) AS paid
        FROM funds f
        LEFT JOIN requests r ON r.fund_id = f.id
        WHERE f.id = ?
        GROUP BY f.id
        """,
        (fund_id,),
    ).fetchone()
    allocation, committed, paid = row["allocation_cents"], row["committed"], row["paid"]
    available = allocation - committed - paid
    return FundSummary(
        fund_id=row["id"],
        name=row["name"],
        allocation_cents=allocation,
        committed_cents=committed,
        paid_cents=paid,
        available_cents=available,
        allocation_display=cents_to_display(allocation),
        committed_display=cents_to_display(committed),
        paid_display=cents_to_display(paid),
        available_display=cents_to_display(available),
    )


_REQUEST_SELECT = """
    SELECT r.*, p.name AS participant_name, f.name AS fund_name
    FROM requests r
    JOIN participants p ON p.id = r.participant_id
    JOIN funds f ON f.id = r.fund_id
"""


def _to_request(row: sqlite3.Row) -> Request:
    return Request(
        request_id=row["id"],
        status=row["status"],
        participant_id=row["participant_id"],
        participant_name=row["participant_name"],
        fund_id=row["fund_id"],
        fund_name=row["fund_name"],
        amount_cents=row["amount_cents"],
        amount_display=cents_to_display(row["amount_cents"]),
        purpose=row["purpose"],
        client_request_id=row["client_request_id"],
        created_by=row["created_by"],
        created_at=row["created_at"],
        decided_by=row["decided_by"],
        decided_at=row["decided_at"],
        decision_reason=row["decision_reason"],
        paid_by=row["paid_by"],
        paid_at=row["paid_at"],
    )


def _load_request(conn: sqlite3.Connection, caller: Caller, request_id: str) -> Request:
    """Load a request only if it belongs to the caller's nonprofit (R13)."""
    row = conn.execute(
        _REQUEST_SELECT + " WHERE r.id = ? AND r.nonprofit_id = ?", (request_id, caller.nonprofit_id)
    ).fetchone()
    if row is None:
        raise AppError(NOT_FOUND, f"Request {request_id} not found.")
    return _to_request(row)


def _require_own_fund(conn: sqlite3.Connection, caller: Caller, fund_id: str) -> None:
    row = conn.execute(
        "SELECT 1 FROM funds WHERE id = ? AND nonprofit_id = ?", (fund_id, caller.nonprofit_id)
    ).fetchone()
    if row is None:
        raise AppError(NOT_FOUND, f"Fund {fund_id} not found.")


def _require_own_participant(conn: sqlite3.Connection, caller: Caller, participant_id: str) -> None:
    row = conn.execute(
        "SELECT 1 FROM participants WHERE id = ? AND nonprofit_id = ?", (participant_id, caller.nonprofit_id)
    ).fetchone()
    if row is None:
        raise AppError(NOT_FOUND, f"Participant {participant_id} not found.")


def _result(conn: sqlite3.Connection, caller: Caller, request_id: str, applied: bool) -> ActionResult:
    request = _load_request(conn, caller, request_id)
    return ActionResult(request=request, applied=applied, fund=_fund_figures(conn, request.fund_id))


# ---------------------------------------------------------------- reads (R12: all roles)


def list_participants(conn: sqlite3.Connection, caller: Caller, name_contains: str | None = None) -> ParticipantList:
    authorize(caller, "read")
    needle = _require_text(name_contains, "name_contains", required=False, max_len=100)
    sql = "SELECT id, name FROM participants WHERE nonprofit_id = ?"
    params: list[object] = [caller.nonprofit_id]
    if needle:
        sql += " AND instr(lower(name), lower(?)) > 0"
        params.append(needle)
    rows = conn.execute(sql + " ORDER BY name", params).fetchall()
    return ParticipantList(participants=[Participant(participant_id=r["id"], name=r["name"]) for r in rows])


def list_funds(conn: sqlite3.Connection, caller: Caller) -> FundList:
    authorize(caller, "read")
    rows = conn.execute(
        "SELECT id FROM funds WHERE nonprofit_id = ? ORDER BY name", (caller.nonprofit_id,)
    ).fetchall()
    return FundList(funds=[_fund_figures(conn, r["id"]) for r in rows])


def get_fund_summary(conn: sqlite3.Connection, caller: Caller, fund_id: str) -> FundSummary:
    authorize(caller, "read")
    fund_id = _require_id(fund_id, "fund_id")
    _require_own_fund(conn, caller, fund_id)
    return _fund_figures(conn, fund_id)


def get_request(conn: sqlite3.Connection, caller: Caller, request_id: str) -> Request:
    authorize(caller, "read")
    return _load_request(conn, caller, _require_id(request_id, "request_id"))


def list_requests(
    conn: sqlite3.Connection,
    caller: Caller,
    status: str | None = None,
    fund_id: str | None = None,
    participant_id: str | None = None,
) -> RequestList:
    authorize(caller, "read")
    status = _require_status(status)
    sql = _REQUEST_SELECT + " WHERE r.nonprofit_id = ?"
    params: list[object] = [caller.nonprofit_id]
    if status:
        sql += " AND r.status = ?"
        params.append(status)
    if fund_id is not None:
        sql += " AND r.fund_id = ?"
        params.append(_require_id(fund_id, "fund_id"))
    if participant_id is not None:
        sql += " AND r.participant_id = ?"
        params.append(_require_id(participant_id, "participant_id"))
    rows = conn.execute(sql + " ORDER BY r.created_at, r.id", params).fetchall()
    return RequestList(requests=[_to_request(r) for r in rows])


# ---------------------------------------------------------------- writes


def create_request(
    conn: sqlite3.Connection,
    caller: Caller,
    participant_id: str,
    fund_id: str,
    amount_cents: int,
    purpose: str,
    client_request_id: str | None = None,
) -> ActionResult:
    """R1: a case worker creates a PENDING request. No money is reserved."""
    authorize(caller, "create_request")
    participant_id = _require_id(participant_id, "participant_id")
    fund_id = _require_id(fund_id, "fund_id")
    amount_cents = _require_amount(amount_cents)
    purpose = _require_text(purpose, "purpose", required=True)  # type: ignore[assignment]
    client_request_id = _require_text(
        client_request_id, "client_request_id", required=False, max_len=MAX_CLIENT_REQUEST_ID
    )

    with db.immediate_transaction(conn):
        _require_own_participant(conn, caller, participant_id)
        _require_own_fund(conn, caller, fund_id)

        if client_request_id is not None:
            existing = conn.execute(
                "SELECT id, participant_id, fund_id, amount_cents, purpose FROM requests"
                " WHERE created_by = ? AND client_request_id = ?",
                (caller.staff_id, client_request_id),
            ).fetchone()
            if existing is not None:
                same = (
                    existing["participant_id"] == participant_id
                    and existing["fund_id"] == fund_id
                    and existing["amount_cents"] == amount_cents
                    and existing["purpose"] == purpose
                )
                if not same:
                    raise AppError(
                        VALIDATION_ERROR,
                        f"client_request_id {client_request_id} was already used for a different request.",
                    )
                request_id = existing["id"]
                applied = False
            else:
                request_id, applied = None, True
        else:
            request_id, applied = None, True

        if applied:
            request_id = "req_" + secrets.token_hex(6)
            conn.execute(
                "INSERT INTO requests (id, nonprofit_id, participant_id, fund_id, amount_cents, purpose,"
                " status, client_request_id, created_by, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    request_id,
                    caller.nonprofit_id,
                    participant_id,
                    fund_id,
                    amount_cents,
                    purpose,
                    PENDING,
                    client_request_id,
                    caller.staff_id,
                    _now(),
                ),
            )
    return _result(conn, caller, request_id, applied)


def approve_request(conn: sqlite3.Connection, caller: Caller, request_id: str) -> ActionResult:
    """R7, R8: reserve the full amount if the fund can cover it, atomically."""
    authorize(caller, "approve_request")
    request_id = _require_id(request_id, "request_id")

    # The write lock is taken before the balance is read, so two approvals
    # can never both see the same money as available.
    with db.immediate_transaction(conn):
        request = _load_request(conn, caller, request_id)
        if request.status == APPROVED:
            applied = False  # R4: a repeated approval changes nothing
        elif request.status != PENDING:
            raise AppError(INVALID_TRANSITION, f"Cannot approve a request that is {request.status}.")
        else:
            fund = _fund_figures(conn, request.fund_id)
            if request.amount_cents > fund.available_cents:
                raise AppError(
                    INSUFFICIENT_FUNDS,
                    f"Request is {cents_to_display(request.amount_cents)} but {fund.name} has only "
                    f"{fund.available_display} available.",
                )
            cursor = conn.execute(
                "UPDATE requests SET status = 'APPROVED', decided_by = ?, decided_at = ?"
                " WHERE id = ? AND nonprofit_id = ? AND status = 'PENDING'",
                (caller.staff_id, _now(), request_id, caller.nonprofit_id),
            )
            if cursor.rowcount != 1:  # defensive: the lock should make this impossible
                raise AppError(INVALID_TRANSITION, "Request changed during approval.")
            applied = True
    return _result(conn, caller, request_id, applied)


def reject_request(
    conn: sqlite3.Connection, caller: Caller, request_id: str, reason: str | None = None
) -> ActionResult:
    """R9: PENDING -> REJECTED; fund figures do not change."""
    authorize(caller, "reject_request")
    request_id = _require_id(request_id, "request_id")
    reason = _require_text(reason, "reason", required=False)

    with db.immediate_transaction(conn):
        request = _load_request(conn, caller, request_id)
        if request.status == REJECTED:
            applied = False
        elif request.status != PENDING:
            raise AppError(INVALID_TRANSITION, f"Cannot reject a request that is {request.status}.")
        else:
            cursor = conn.execute(
                "UPDATE requests SET status = 'REJECTED', decided_by = ?, decided_at = ?, decision_reason = ?"
                " WHERE id = ? AND nonprofit_id = ? AND status = 'PENDING'",
                (caller.staff_id, _now(), reason, request_id, caller.nonprofit_id),
            )
            if cursor.rowcount != 1:  # defensive: the lock should make this impossible
                raise AppError(INVALID_TRANSITION, "Request changed during rejection.")
            applied = True
    return _result(conn, caller, request_id, applied)


def record_payment(conn: sqlite3.Connection, caller: Caller, request_id: str) -> ActionResult:
    """R10: APPROVED -> PAID, once. Committed becomes paid; available is unchanged."""
    authorize(caller, "record_payment")
    request_id = _require_id(request_id, "request_id")

    with db.immediate_transaction(conn):
        request = _load_request(conn, caller, request_id)
        if request.status == PAID:
            applied = False  # R4/R10: a retried payment changes nothing
        elif request.status != APPROVED:
            raise AppError(INVALID_TRANSITION, f"Cannot pay a request that is {request.status}; it must be APPROVED.")
        else:
            cursor = conn.execute(
                "UPDATE requests SET status = 'PAID', paid_by = ?, paid_at = ?"
                " WHERE id = ? AND nonprofit_id = ? AND status = 'APPROVED'",
                (caller.staff_id, _now(), request_id, caller.nonprofit_id),
            )
            if cursor.rowcount != 1:  # defensive: the lock should make this impossible
                raise AppError(INVALID_TRANSITION, "Request changed during payment.")
            applied = True
    return _result(conn, caller, request_id, applied)
