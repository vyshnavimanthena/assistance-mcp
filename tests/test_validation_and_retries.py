"""Input validation, retried creates and the reset command (R5, R15, R17)."""

import pytest
from conftest import CB_CASEWORKER, CB_MANAGER, RAVI, RENT, snapshot

from assistance import db, seed, service
from assistance.errors import NOT_FOUND, VALIDATION_ERROR, AppError
from assistance.models import cents_to_display


@pytest.mark.parametrize(
    "amount, purpose",
    [
        (0, "Rent"),
        (-500, "Rent"),
        (300.5, "Rent"),
        (300.0, "Rent"),  # a float is refused even if whole: amounts are integers only
        ("30000", "Rent"),
        (True, "Rent"),
        (service.MAX_AMOUNT_CENTS + 1, "Rent"),
        (30_000, ""),
        (30_000, "   "),
        (30_000, "x" * 501),
        (30_000, None),
    ],
)
def test_invalid_create_inputs_save_nothing(conn, who, amount, purpose):
    """A16, R5, R15."""
    with pytest.raises(AppError) as err:
        service.create_request(conn, who(CB_CASEWORKER), RAVI, RENT, amount, purpose)
    assert err.value.code == VALIDATION_ERROR
    assert snapshot(conn) == []


@pytest.mark.parametrize("participant_id, fund_id", [("part_nobody", RENT), (RAVI, "fund_nobody")])
def test_unknown_participant_or_fund(conn, who, participant_id, fund_id):
    """R1, R15."""
    with pytest.raises(AppError) as err:
        service.create_request(conn, who(CB_CASEWORKER), participant_id, fund_id, 100, "Rent")
    assert err.value.code == NOT_FOUND
    assert snapshot(conn) == []


@pytest.mark.parametrize("request_id", ["", "  ", None, 42])
def test_invalid_request_id(conn, who, request_id):
    """R15."""
    with pytest.raises(AppError) as err:
        service.approve_request(conn, who(CB_MANAGER), request_id)
    assert err.value.code == VALIDATION_ERROR


def test_unknown_request_is_not_found(conn, who):
    with pytest.raises(AppError) as err:
        service.approve_request(conn, who(CB_MANAGER), "req_doesnotexist")
    assert err.value.code == NOT_FOUND


def test_invalid_status_filter(conn, who):
    with pytest.raises(AppError) as err:
        service.list_requests(conn, who(CB_MANAGER), status="DONE")
    assert err.value.code == VALIDATION_ERROR


def test_retried_create_with_same_client_request_id_returns_original(conn, who):
    """A18: a network retry of create does not make a second request."""
    caller = who(CB_CASEWORKER)
    first = service.create_request(conn, caller, RAVI, RENT, 30_000, "Rent", client_request_id="abc-1")
    second = service.create_request(conn, caller, RAVI, RENT, 30_000, "Rent", client_request_id="abc-1")
    assert first.applied is True and second.applied is False
    assert first.request.request_id == second.request.request_id
    assert len(snapshot(conn)) == 1


def test_reused_client_request_id_with_different_details_is_refused(conn, who):
    caller = who(CB_CASEWORKER)
    service.create_request(conn, caller, RAVI, RENT, 30_000, "Rent", client_request_id="abc-1")
    with pytest.raises(AppError) as err:
        service.create_request(conn, caller, RAVI, RENT, 99_999, "Rent", client_request_id="abc-1")
    assert err.value.code == VALIDATION_ERROR
    assert len(snapshot(conn)) == 1


def test_creates_without_client_request_id_are_separate(conn, who):
    caller = who(CB_CASEWORKER)
    service.create_request(conn, caller, RAVI, RENT, 30_000, "Rent")
    service.create_request(conn, caller, RAVI, RENT, 30_000, "Rent")
    assert len(snapshot(conn)) == 2


@pytest.mark.parametrize(
    "cents, text", [(0, "$0.00"), (1, "$0.01"), (30_000, "$300.00"), (1_000_000, "$10,000.00"), (-10_050, "-$100.50")]
)
def test_money_display_is_exact(cents, text):
    """R5: display strings are built from integer cents, never floats."""
    assert cents_to_display(cents) == text


def test_reset_restores_seed_data(tmp_path, who, make_request, db_file):
    """R17: reset wipes requests and recreates the same seed data."""
    make_request()
    seed.reset(db_file)
    conn = db.connect(db_file)
    try:
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in
                  ("nonprofits", "staff", "participants", "funds", "requests")}
    finally:
        conn.close()
    assert counts == {"nonprofits": 2, "staff": 6, "participants": 6, "funds": 4, "requests": 0}
