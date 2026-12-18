"""Reproducible MCP client demonstration (no language model involved).

Resets a separate demo database, then, over MCP stdio, using the right
fixture identity for each step:
  1. discovers the tools                (case worker)
  2. creates a $300.00 request          (case worker)
  3. approves it                        (program manager)
  4. records the payment                (finance)
  5. retrieves the final fund summary   (finance)

Each step launches the server with a different ASSIST_STAFF_ID, as a real
client configuration would. Run: .venv/bin/python scripts/demo_client.py
"""

import asyncio
import sys
from pathlib import Path

from mcp import Client, StdioServerParameters

from assistance import seed

DEMO_DB = Path(__file__).resolve().parents[1] / "data" / "demo.db"


def params(staff_id: str) -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "assistance.server"],
        env={"ASSIST_DB_PATH": str(DEMO_DB), "ASSIST_STAFF_ID": staff_id},
    )


async def as_staff(staff_id: str, tool: str, arguments: dict):
    async with Client(params(staff_id)) as client:
        result = await client.call_tool(tool, arguments)
    if result.is_error:
        raise SystemExit(f"{tool} failed: {result.content[0].text}")
    return result.structured_content


def money(fund: dict) -> str:
    return (f"allocation {fund['allocation_display']} | committed {fund['committed_display']}"
            f" | paid {fund['paid_display']} | available {fund['available_display']}")


async def main() -> None:
    seed.reset(DEMO_DB)
    print(f"Demo database reset: {DEMO_DB}\n")

    print("1. Discover tools (as staff_cb_caseworker)")
    async with Client(params("staff_cb_caseworker")) as client:
        tools = (await client.list_tools()).tools
    for tool in tools:
        print(f"   - {tool.name}: {tool.description.splitlines()[0]}")

    print("\n2. Create a $300.00 rent request for Ravi Kumar (as staff_cb_caseworker)")
    created = await as_staff("staff_cb_caseworker", "create_request", {
        "participant_id": "part_cb_ravi",
        "fund_id": "fund_cb_rent",
        "amount_cents": 30000,
        "purpose": "December rent",
        "client_request_id": "demo-1",
    })
    request_id = created["request"]["request_id"]
    print(f"   {request_id} is {created['request']['status']}")
    print(f"   Rent fund: {money(created['fund'])}")

    print("\n3. Approve it (as staff_cb_manager)")
    approved = await as_staff("staff_cb_manager", "approve_request", {"request_id": request_id})
    print(f"   {request_id} is {approved['request']['status']}")
    print(f"   Rent fund: {money(approved['fund'])}")

    print("\n4. Record the payment (as staff_cb_finance)")
    paid = await as_staff("staff_cb_finance", "record_payment", {"request_id": request_id})
    print(f"   {request_id} is {paid['request']['status']}")

    print("\n5. Final funding summary (as staff_cb_finance)")
    summary = await as_staff("staff_cb_finance", "get_fund_summary", {"fund_id": "fund_cb_rent"})
    print(f"   {summary['name']}: {money(summary)}")

    expected = (0, 30000, 970000)
    actual = (summary["committed_cents"], summary["paid_cents"], summary["available_cents"])
    print("\nResult:", "as expected" if actual == expected else f"UNEXPECTED {actual}")
    if actual != expected:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
