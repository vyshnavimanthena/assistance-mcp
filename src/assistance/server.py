"""MCP server: nine tools, each a thin wrapper over one service function.

Each call: open a connection -> resolve the caller from ASSIST_STAFF_ID (R11)
-> run the business rule -> return a structured result (R16). Business
failures become MCP tool errors whose text includes the error code.
Logs go to stderr only; stdout carries MCP messages (R18).
"""

import logging
import sys
from collections.abc import Callable
from typing import Annotated, Literal, TypeVar

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

from . import db, identity, service
from .errors import AppError
from .models import ActionResult, FundList, FundSummary, ParticipantList, Request, RequestList

log = logging.getLogger("assistance.server")
T = TypeVar("T")

READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
# create_request repeats safely only when the client sends a client_request_id, so it is not marked idempotent.
CREATE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)

RequestId = Annotated[str, Field(min_length=1, description="Request ID, e.g. req_1a2b3c4d5e6f")]
FundId = Annotated[str, Field(min_length=1, description="Fund ID from list_funds, e.g. fund_cb_rent")]

mcp = MCPServer(
    "community-bridge-assistance",
    instructions=(
        "Emergency assistance funding for one nonprofit. The caller's identity, role and nonprofit are fixed "
        "by the server. Amounts are whole cents in USD: $300.00 is 30000. Requests move PENDING -> APPROVED "
        "-> PAID, or PENDING -> REJECTED. Approval reserves money; payment moves it from committed to paid."
    ),
)


def _call(fn: Callable[..., T], *args: object, **kwargs: object) -> T:
    conn = db.connect()
    try:
        caller = identity.current_caller(conn)
        log.info("%s called by %s (%s)", fn.__name__, caller.staff_id, caller.role)
        return fn(conn, caller, *args, **kwargs)
    except AppError as exc:
        log.info("%s refused: %s", fn.__name__, exc)
        raise ToolError(str(exc)) from None
    finally:
        conn.close()


# ---------------------------------------------------------------- read tools (any role)


@mcp.tool(annotations=READ)
def list_participants(
    name_contains: Annotated[str | None, Field(description="Optional text to match in the name")] = None,
) -> ParticipantList:
    """List participants of the caller's nonprofit. Any staff role may call this."""
    return _call(service.list_participants, name_contains)


@mcp.tool(annotations=READ)
def list_funds() -> FundList:
    """List the caller's nonprofit's funds with allocation, committed, paid and available amounts.
    Any staff role may call this."""
    return _call(service.list_funds)


@mcp.tool(annotations=READ)
def get_fund_summary(fund_id: FundId) -> FundSummary:
    """Show one fund's allocation, committed (approved, not yet paid), paid and available amounts.
    Available = allocation - committed - paid. Any staff role may call this."""
    return _call(service.get_fund_summary, fund_id)


@mcp.tool(annotations=READ)
def get_request(request_id: RequestId) -> Request:
    """Get one assistance request with its status and history. Any staff role may call this."""
    return _call(service.get_request, request_id)


@mcp.tool(annotations=READ)
def list_requests(
    status: Annotated[
        Literal["PENDING", "APPROVED", "REJECTED", "PAID"] | None, Field(description="Optional status filter")
    ] = None,
    fund_id: Annotated[str | None, Field(description="Optional fund filter")] = None,
    participant_id: Annotated[str | None, Field(description="Optional participant filter")] = None,
) -> RequestList:
    """List assistance requests of the caller's nonprofit, oldest first. Any staff role may call this."""
    return _call(service.list_requests, status, fund_id, participant_id)


# ---------------------------------------------------------------- write tools (one role each)


@mcp.tool(annotations=CREATE)
def create_request(
    participant_id: Annotated[str, Field(min_length=1, description="Participant ID from list_participants")],
    fund_id: FundId,
    amount_cents: Annotated[
        # strict: without it the schema layer turns true into 1 and "300" into 300 before our checks run
        int, Field(strict=True, ge=1, le=service.MAX_AMOUNT_CENTS, description="Amount in whole US cents: $300.00 is 30000")
    ],
    purpose: Annotated[str, Field(min_length=1, max_length=500, description="What the money is for, e.g. 'December rent'")],
    client_request_id: Annotated[
        str | None,
        Field(min_length=1, max_length=100, description="Optional key that makes retries safe: resending the same key returns the original request"),
    ] = None,
) -> ActionResult:
    """Submit an assistance request. Case workers only. The request starts PENDING and reserves no money.
    Requests cannot be edited after submission."""
    return _call(service.create_request, participant_id, fund_id, amount_cents, purpose, client_request_id)


@mcp.tool(annotations=WRITE)
def approve_request(request_id: RequestId) -> ActionResult:
    """Approve a PENDING request and reserve its full amount from the fund. Program managers only.
    Fails with INSUFFICIENT_FUNDS if the fund's available amount is too low. Repeating it on an
    already approved request changes nothing (applied=false)."""
    return _call(service.approve_request, request_id)


@mcp.tool(annotations=WRITE)
def reject_request(
    request_id: RequestId,
    reason: Annotated[str | None, Field(max_length=500, description="Optional reason for the rejection")] = None,
) -> ActionResult:
    """Reject a PENDING request. Program managers only. Fund amounts do not change.
    Repeating it on an already rejected request changes nothing (applied=false)."""
    return _call(service.reject_request, request_id, reason)


@mcp.tool(annotations=WRITE)
def record_payment(request_id: RequestId) -> ActionResult:
    """Record the simulated payment of an APPROVED request for its full amount. Finance staff only.
    Moves the amount from committed to paid; available does not change. A payment takes effect once:
    repeating it changes nothing (applied=false)."""
    return _call(service.record_payment, request_id)


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    path = db.db_path()
    if not path.exists():
        log.error("No database at %s. Run `assistance-reset` first.", path)
        sys.exit(1)
    log.info("Starting MCP server on stdio with database %s", path)
    mcp.run()  # stdio transport


if __name__ == "__main__":
    main()
