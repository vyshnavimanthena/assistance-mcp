"""Competing approvals cannot overspend a fund (A9, R8).

Each thread uses its own SQLite connection, exactly as separate MCP server
processes would. A barrier releases them at the same moment, and the balance
read is slowed down so that, without the lock, both would read the same
balance before either writes. The last test removes the lock on purpose and
checks that these tests would then catch the overspend.
"""

import contextlib
import threading
import time

import pytest
from conftest import CB_CASEWORKER, CB_FINANCE, CB_MANAGER, RAVI, RENT

from assistance import db, seed, service
from assistance.errors import INSUFFICIENT_FUNDS, AppError
from assistance.identity import resolve_caller

real_fund_figures = service._fund_figures


def slow_fund_figures(conn, fund_id):
    figures = real_fund_figures(conn, fund_id)
    time.sleep(0.05)  # widen the gap between "read balance" and "write approval"
    return figures


def setup_fund_with(db_file, available_cents, request_amounts):
    """Reduce the rent fund to `available_cents` and create pending requests."""
    conn = db.connect(db_file)
    try:
        worker = resolve_caller(conn, CB_CASEWORKER)
        manager = resolve_caller(conn, CB_MANAGER)
        filler = service.create_request(conn, worker, RAVI, RENT, 1_000_000 - available_cents, "Earlier awards")
        service.approve_request(conn, manager, filler.request.request_id)
        return [service.create_request(conn, worker, RAVI, RENT, a, "Rent").request.request_id for a in request_amounts]
    finally:
        conn.close()


def approve_all_at_once(db_file, request_ids):
    """Approve every request in its own thread and connection, all released together."""
    barrier = threading.Barrier(len(request_ids))
    outcomes: dict[str, str] = {}

    def worker(rid: str) -> None:
        conn = db.connect(db_file)
        try:
            manager = resolve_caller(conn, CB_MANAGER)
            barrier.wait()
            service.approve_request(conn, manager, rid)
            outcomes[rid] = "APPROVED"
        except AppError as exc:
            outcomes[rid] = exc.code
        finally:
            conn.close()

    threads = [threading.Thread(target=worker, args=(rid,)) for rid in request_ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return outcomes


def available(db_file) -> int:
    conn = db.connect(db_file)
    try:
        return service.get_fund_summary(conn, resolve_caller(conn, CB_MANAGER), RENT).available_cents
    finally:
        conn.close()


@pytest.mark.parametrize("attempt", range(20))
def test_two_competing_approvals_never_overspend(tmp_path, monkeypatch, attempt):
    """A9: $400 available, two $300 approvals at once -> exactly one wins, $100 left."""
    monkeypatch.setattr(service, "_fund_figures", slow_fund_figures)
    db_file = seed.reset(tmp_path / "race.db")
    ids = setup_fund_with(db_file, 40_000, [30_000, 30_000])

    outcomes = approve_all_at_once(db_file, ids)

    assert sorted(outcomes.values()) == ["APPROVED", INSUFFICIENT_FUNDS]
    assert available(db_file) == 10_000


def test_ten_competing_approvals_exactly_three_fit(tmp_path, monkeypatch):
    """A9 at scale: $1,000 available, ten $300 approvals at once -> exactly three win."""
    monkeypatch.setattr(service, "_fund_figures", slow_fund_figures)
    db_file = seed.reset(tmp_path / "race10.db")
    ids = setup_fund_with(db_file, 100_000, [30_000] * 10)

    outcomes = approve_all_at_once(db_file, ids)

    assert list(outcomes.values()).count("APPROVED") == 3
    assert list(outcomes.values()).count(INSUFFICIENT_FUNDS) == 7
    assert available(db_file) == 10_000


def test_the_race_test_detects_overspending_when_the_lock_is_removed(tmp_path, monkeypatch):
    """Checks the test itself: with the transaction replaced by a no-op, the same race overspends.

    This proves the tests above pass because of the lock, not because of luck in timing.
    """

    @contextlib.contextmanager
    def no_transaction(conn):
        yield conn  # each statement autocommits separately: read and write are no longer atomic

    monkeypatch.setattr(db, "immediate_transaction", no_transaction)
    monkeypatch.setattr(service, "_fund_figures", slow_fund_figures)
    db_file = seed.reset(tmp_path / "unsafe.db")
    ids = setup_fund_with(db_file, 40_000, [30_000, 30_000])

    outcomes = approve_all_at_once(db_file, ids)

    assert list(outcomes.values()) == ["APPROVED", "APPROVED"]
    assert available(db_file) == -20_000  # the overspend the lock prevents


@pytest.mark.parametrize(
    "action, start, changed_to",
    [
        ("approve", "PENDING", "REJECTED"),
        ("reject", "PENDING", "APPROVED"),
        ("pay", "APPROVED", "PAID"),
    ],
)
def test_status_guard_refuses_a_stale_read(conn, who, make_request, monkeypatch, action, start, changed_to):
    """R4, R8: second line of defence behind the lock.

    The lock makes this impossible in practice, so we fake it: each action is handed a stale copy of
    the request (still `start`) while the row has already moved to `changed_to`. The UPDATE's
    `AND status = ...` guard must change nothing and the action must refuse, not report success.
    """
    request_id = make_request()
    if start == "APPROVED":
        service.approve_request(conn, who(CB_MANAGER), request_id)
    stale = service.get_request(conn, who(CB_MANAGER), request_id)
    conn.execute("UPDATE requests SET status = ? WHERE id = ?", (changed_to, request_id))
    monkeypatch.setattr(service, "_load_request", lambda *_: stale)

    calls = {
        "approve": lambda: service.approve_request(conn, who(CB_MANAGER), request_id),
        "reject": lambda: service.reject_request(conn, who(CB_MANAGER), request_id),
        "pay": lambda: service.record_payment(conn, who(CB_FINANCE), request_id),
    }
    with pytest.raises(AppError) as excinfo:
        calls[action]()
    assert excinfo.value.code == "INVALID_TRANSITION"
    monkeypatch.undo()
    assert service.get_request(conn, who(CB_MANAGER), request_id).status == changed_to
