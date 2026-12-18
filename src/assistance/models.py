"""Output shapes. The MCP SDK turns these into each tool's output schema (R16)."""

from pydantic import BaseModel, Field


def cents_to_display(cents: int) -> str:
    """Format integer cents as USD text without using floats: 30000 -> '$300.00'."""
    sign = "-" if cents < 0 else ""
    dollars, rest = divmod(abs(cents), 100)
    return f"{sign}${dollars:,}.{rest:02d}"


class FundSummary(BaseModel):
    fund_id: str
    name: str
    allocation_cents: int
    committed_cents: int = Field(description="Sum of APPROVED requests")
    paid_cents: int = Field(description="Sum of PAID requests")
    available_cents: int = Field(description="allocation - committed - paid")
    allocation_display: str
    committed_display: str
    paid_display: str
    available_display: str


class Participant(BaseModel):
    participant_id: str
    name: str


class Request(BaseModel):
    request_id: str
    status: str
    participant_id: str
    participant_name: str
    fund_id: str
    fund_name: str
    amount_cents: int
    amount_display: str
    purpose: str
    client_request_id: str | None
    created_by: str
    created_at: str
    decided_by: str | None
    decided_at: str | None
    decision_reason: str | None
    paid_by: str | None
    paid_at: str | None


class ActionResult(BaseModel):
    request: Request
    applied: bool = Field(description="False when the call repeated an action already done and changed nothing")
    fund: FundSummary = Field(description="The fund's figures after this action")


class ParticipantList(BaseModel):
    participants: list[Participant]


class FundList(BaseModel):
    funds: list[FundSummary]


class RequestList(BaseModel):
    requests: list[Request]
