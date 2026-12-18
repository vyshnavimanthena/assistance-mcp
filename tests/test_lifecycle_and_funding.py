"""Request states, transitions and fund figures (R1-R4, R6, R7, R9, R10, R15)."""

import pytest
from conftest import CB_CASEWORKER, CB_FINANCE, CB_MANAGER, RAVI, RENT, snapshot

from assistance import service
from assistance.errors import INSUFFICIENT_FUNDS, INVALID_TRANSITION, AppError


def figures(conn, who, fund_id=RENT):
    f = service.get_fund_summary(conn, who(CB_MANAGER), fund_id)
    return f.committed_cents, f.paid_cents, f.available_cents


def test_business_case_example_300_on_10000(conn, who):
    """A1-A3, R1, R6, R10: create reserves nothing, approve commits, pay moves committed to paid."""
    created = service.create_request(conn, who(CB_CASEWORKER), RAVI, RENT, 30_000, "December rent")
    assert created.request.status == "PENDING" and created.applied
    assert figures(conn, who) == (0, 0, 1_000_000)

    approved = service.approve_request(conn, who(CB_MANAGER), created.request.request_id)
    assert approved.request.status == "APPROVED" and approved.applied
    assert figures(conn, who) == (30_000, 0, 970_000)
    assert approved.fund.available_display == "$9,700.00"

    paid = service.record_payment(conn, who(CB_FINANCE), created.request.request_id)
    assert paid.request.status == "PAID" and paid.applied
    assert figures(conn, who) == (0, 30_000, 970_000)
    assert (paid.fund.committed_display, paid.fund.paid_display) == ("$0.00", "$300.00")
    assert paid.request.decided_by == CB_MANAGER and paid.request.paid_by == CB_FINANCE


def test_pending_requests_reserve_nothing(conn, who, make_request):
    """R6: a $10,000 fund with one $300 approved and one $500 pending has $9,700 available."""
    approved = make_request(30_000)
    make_request(50_000)
    service.approve_request(conn, who(CB_MANAGER), approved)
    assert figures(conn, who) == (30_000, 0, 970_000)


def test_reject_leaves_fund_unchanged(conn, who, make_request):
    """A6, R9."""
    rid = make_request()
    result = service.reject_request(conn, who(CB_MANAGER), rid, "Duplicate of an earlier request")
    assert result.request.status == "REJECTED" and result.applied
    assert result.request.decision_reason == "Duplicate of an earlier request"
    assert figures(conn, who) == (0, 0, 1_000_000)


def test_repeated_approval_changes_nothing(conn, who, make_request):
    """A4, R4: a retried approval reports applied=false and reserves once."""
    rid = make_request()
    service.approve_request(conn, who(CB_MANAGER), rid)
    before = snapshot(conn)
    again = service.approve_request(conn, who(CB_MANAGER), rid)
    assert again.applied is False and again.request.status == "APPROVED"
    assert snapshot(conn) == before
    assert figures(conn, who) == (30_000, 0, 970_000)


def test_payment_retry_takes_effect_once(conn, who, make_request):
    """A5, R4, R10."""
    rid = make_request()
    service.approve_request(conn, who(CB_MANAGER), rid)
    service.record_payment(conn, who(CB_FINANCE), rid)
    before = snapshot(conn)
    for _ in range(3):
        again = service.record_payment(conn, who(CB_FINANCE), rid)
        assert again.applied is False
    assert snapshot(conn) == before
    assert figures(conn, who) == (0, 30_000, 970_000)


def test_repeated_rejection_changes_nothing(conn, who, make_request):
    """R4."""
    rid = make_request()
    service.reject_request(conn, who(CB_MANAGER), rid)
    before = snapshot(conn)
    assert service.reject_request(conn, who(CB_MANAGER), rid).applied is False
    assert snapshot(conn) == before


# Every (state, action) pair that the specification forbids (SPEC section 5, R2).
@pytest.mark.parametrize(
    "setup, action, actor",
    [
        ("pending", service.record_payment, CB_FINANCE),  # A8: pay before approval
        ("approved", service.reject_request, CB_MANAGER),
        ("rejected", service.approve_request, CB_MANAGER),  # A7
        ("rejected", service.record_payment, CB_FINANCE),
        ("paid", service.approve_request, CB_MANAGER),
        ("paid", service.reject_request, CB_MANAGER),
    ],
)
def test_forbidden_transitions(conn, who, make_request, setup, action, actor):
    """R2, R15: an invalid transition fails and leaves the request and fund unchanged."""
    rid = make_request()
    if setup in ("approved", "paid"):
        service.approve_request(conn, who(CB_MANAGER), rid)
    if setup == "paid":
        service.record_payment(conn, who(CB_FINANCE), rid)
    if setup == "rejected":
        service.reject_request(conn, who(CB_MANAGER), rid)
    before, money = snapshot(conn), figures(conn, who)

    with pytest.raises(AppError) as err:
        action(conn, who(actor), rid)
    assert err.value.code == INVALID_TRANSITION
    assert snapshot(conn) == before and figures(conn, who) == money


def test_insufficient_funds_leaves_request_pending(conn, who, make_request):
    """A10, R7, R15."""
    big = make_request(990_000)
    service.approve_request(conn, who(CB_MANAGER), big)  # $100 left
    small = make_request(20_000)
    before = snapshot(conn)
    with pytest.raises(AppError) as err:
        service.approve_request(conn, who(CB_MANAGER), small)
    assert err.value.code == INSUFFICIENT_FUNDS
    assert service.get_request(conn, who(CB_MANAGER), small).status == "PENDING"
    assert snapshot(conn) == before
    assert figures(conn, who) == (990_000, 0, 10_000)


def test_approval_of_exactly_the_available_amount_succeeds(conn, who, make_request):
    """R7 boundary: amount equal to available is allowed; available reaches $0.00, never below."""
    rid = make_request(1_000_000)
    service.approve_request(conn, who(CB_MANAGER), rid)
    assert figures(conn, who) == (1_000_000, 0, 0)
    with pytest.raises(AppError) as err:
        service.approve_request(conn, who(CB_MANAGER), make_request(1))
    assert err.value.code == INSUFFICIENT_FUNDS


def test_paid_money_stays_spent(conn, who, make_request):
    """R6, R10: paid amounts keep counting against the fund."""
    first = make_request(600_000)
    service.approve_request(conn, who(CB_MANAGER), first)
    service.record_payment(conn, who(CB_FINANCE), first)
    with pytest.raises(AppError) as err:
        service.approve_request(conn, who(CB_MANAGER), make_request(500_000))
    assert err.value.code == INSUFFICIENT_FUNDS
    assert figures(conn, who) == (0, 600_000, 400_000)


def test_requests_have_no_edit_operation(conn, who, make_request):
    """R3: there is no tool or service function that edits amount, purpose, fund or participant."""
    from assistance import server

    names = {t.name for t in server.mcp._tool_manager.list_tools()}
    assert not any(n.startswith(("update_", "edit_", "set_")) for n in names)
    rid = make_request(30_000)
    service.approve_request(conn, who(CB_MANAGER), rid)
    request = service.get_request(conn, who(CB_MANAGER), rid)
    assert (request.amount_cents, request.purpose, request.fund_id) == (30_000, "Rent", RENT)
