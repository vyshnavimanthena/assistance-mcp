"""End to end through MCP over stdio (R11, R13, R16, R18, A19).

Each test starts the real server as a subprocess, the same way an MCP client
such as Claude Desktop would, with a fixture identity in its environment.
"""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

from assistance import seed

EXPECTED_TOOLS = {
    "list_participants",
    "list_funds",
    "get_fund_summary",
    "get_request",
    "list_requests",
    "create_request",
    "approve_request",
    "reject_request",
    "record_payment",
}


def server_params(db_file: Path, staff_id: str | None) -> StdioServerParameters:
    env = {"ASSIST_DB_PATH": str(db_file)}
    if staff_id is not None:
        env["ASSIST_STAFF_ID"] = staff_id
    return StdioServerParameters(command=sys.executable, args=["-m", "assistance.server"], env=env)


async def call(db_file: Path, staff_id: str | None, tool: str, args: dict | None = None):
    async with Client(server_params(db_file, staff_id)) as client:
        return await client.call_tool(tool, args or {})


@pytest.fixture
def db_file(tmp_path: Path) -> Path:
    return seed.reset(tmp_path / "e2e.db")


def test_tools_are_discoverable_with_schemas(db_file):
    """A19, R16: nine tools, each with a description, input schema and output schema."""

    async def scenario():
        async with Client(server_params(db_file, "staff_cb_caseworker")) as client:
            return (await client.list_tools()).tools

    tools = asyncio.run(scenario())
    assert {t.name for t in tools} == EXPECTED_TOOLS
    for tool in tools:
        assert tool.description, tool.name
        assert tool.input_schema["type"] == "object", tool.name
        assert tool.output_schema and tool.output_schema.get("properties"), tool.name
    amount = next(t for t in tools if t.name == "create_request").input_schema["properties"]["amount_cents"]
    assert amount["type"] == "integer" and amount["minimum"] == 1
    # Only create_request may duplicate on a blind retry (without client_request_id), so only it is not idempotent.
    not_idempotent = {t.name for t in tools if not t.annotations.idempotent_hint}
    assert not_idempotent == {"create_request"}


def test_full_workflow_across_three_roles(db_file):
    """A1-A3 and A5 through MCP: create, approve, pay, retry payment, read the summary."""

    async def scenario():
        created = await call(db_file, "staff_cb_caseworker", "create_request", {
            "participant_id": "part_cb_ravi", "fund_id": "fund_cb_rent",
            "amount_cents": 30000, "purpose": "December rent",
        })
        rid = created.structured_content["request"]["request_id"]
        approved = await call(db_file, "staff_cb_manager", "approve_request", {"request_id": rid})
        paid = await call(db_file, "staff_cb_finance", "record_payment", {"request_id": rid})
        retry = await call(db_file, "staff_cb_finance", "record_payment", {"request_id": rid})
        summary = await call(db_file, "staff_cb_finance", "get_fund_summary", {"fund_id": "fund_cb_rent"})
        return created, approved, paid, retry, summary

    created, approved, paid, retry, summary = asyncio.run(scenario())
    for result in (created, approved, paid, retry, summary):
        assert result.is_error is False
    assert created.structured_content["request"]["status"] == "PENDING"
    assert approved.structured_content["fund"]["available_cents"] == 970_000
    assert paid.structured_content["request"]["status"] == "PAID"
    assert retry.structured_content["applied"] is False
    s = summary.structured_content
    assert (s["committed_cents"], s["paid_cents"], s["available_cents"]) == (0, 30_000, 970_000)
    assert s["available_display"] == "$9,700.00"


@pytest.mark.parametrize("staff_id", [None, "staff_nobody"])
def test_missing_or_unknown_identity_through_mcp(db_file, staff_id):
    """A15, R11."""
    result = asyncio.run(call(db_file, staff_id, "list_funds"))
    assert result.is_error is True
    assert "UNAUTHENTICATED" in result.content[0].text


def test_wrong_role_and_other_nonprofit_through_mcp(db_file):
    """A11, A13, R12, R13."""

    async def scenario():
        created = await call(db_file, "staff_cb_caseworker", "create_request", {
            "participant_id": "part_cb_ravi", "fund_id": "fund_cb_rent", "amount_cents": 100, "purpose": "Bus fare",
        })
        rid = created.structured_content["request"]["request_id"]
        own_role = await call(db_file, "staff_cb_caseworker", "approve_request", {"request_id": rid})
        other_np = await call(db_file, "staff_hk_manager", "approve_request", {"request_id": rid})
        still = await call(db_file, "staff_cb_manager", "get_request", {"request_id": rid})
        return own_role, other_np, still

    own_role, other_np, still = asyncio.run(scenario())
    assert own_role.is_error and "FORBIDDEN" in own_role.content[0].text
    assert other_np.is_error and "NOT_FOUND" in other_np.content[0].text
    assert still.structured_content["status"] == "PENDING"


@pytest.mark.parametrize("amount", [0, -5, 300.5, "abc", True, "30000", 30000.0, None])
def test_schema_rejects_invalid_amounts_through_mcp(db_file, amount):
    """A16, R5, R15: the input schema refuses bad amounts before any code runs."""

    async def scenario():
        bad = await call(db_file, "staff_cb_caseworker", "create_request", {
            "participant_id": "part_cb_ravi", "fund_id": "fund_cb_rent", "amount_cents": amount, "purpose": "Rent",
        })
        listed = await call(db_file, "staff_cb_caseworker", "list_requests")
        return bad, listed

    bad, listed = asyncio.run(scenario())
    assert bad.is_error is True
    assert listed.structured_content["requests"] == []


def test_competing_approvals_from_two_server_processes(db_file):
    """A9, R8 across real processes: two managers' servers approve at once; one wins."""

    async def scenario():
        ids = []
        filler = await call(db_file, "staff_cb_caseworker", "create_request", {
            "participant_id": "part_cb_ravi", "fund_id": "fund_cb_rent", "amount_cents": 960_000, "purpose": "Earlier",
        })
        await call(db_file, "staff_cb_manager", "approve_request",
                   {"request_id": filler.structured_content["request"]["request_id"]})
        for _ in range(2):
            r = await call(db_file, "staff_cb_caseworker", "create_request", {
                "participant_id": "part_cb_ravi", "fund_id": "fund_cb_rent", "amount_cents": 30_000, "purpose": "Rent",
            })
            ids.append(r.structured_content["request"]["request_id"])
        results = await asyncio.gather(*[
            call(db_file, "staff_cb_manager", "approve_request", {"request_id": rid}) for rid in ids
        ])
        summary = await call(db_file, "staff_cb_manager", "get_fund_summary", {"fund_id": "fund_cb_rent"})
        return results, summary

    results, summary = asyncio.run(scenario())
    assert sorted(r.is_error for r in results) == [False, True]
    assert "INSUFFICIENT_FUNDS" in next(r for r in results if r.is_error).content[0].text
    assert summary.structured_content["available_cents"] == 10_000


def test_stdout_carries_only_protocol_messages(db_file):
    """R18: every stdout line is a JSON-RPC message; logs appear on stderr."""
    env = {**os.environ, "ASSIST_DB_PATH": str(db_file), "ASSIST_STAFF_ID": "staff_cb_manager"}
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "raw-test", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "list_funds", "arguments": {}}},
    ]
    proc = subprocess.Popen(
        [sys.executable, "-m", "assistance.server"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
    )
    lines = []
    try:
        for message in messages:
            proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()
        # Keep stdin open until the tool reply arrives: on EOF the server shuts
        # down and may drop a call still in flight.
        while True:
            line = proc.stdout.readline()
            assert line, "server closed stdout before answering the tool call"
            lines.append(line)
            if json.loads(line).get("id") == 2:
                break
    finally:
        proc.stdin.close()
        stderr = proc.stderr.read()
        proc.wait(timeout=30)
    for line in lines:
        assert json.loads(line)["jsonrpc"] == "2.0"
    assert "list_funds called by staff_cb_manager" in stderr
