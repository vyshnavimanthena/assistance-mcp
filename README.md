# Emergency Assistance Funding: MCP server

A headless MCP server for Community Bridge's assistance-request workflow. Case workers submit requests, program managers approve or reject them, finance records simulated payments, and everyone can see request status and fund figures. The server enforces the money rules, roles and nonprofit boundaries; the AI client only calls tools.

| Document | What it holds |
| --- | --- |
| `SPEC.md` | The specification, committed before any code (`f7fb4f3`) |
| `CHANGES.md` | Changes made to the specification during implementation, with reasons |
| `TRACEABILITY.md` | Requirement → code → test, and acceptance criterion → test |
| `AI_WORKFLOW.md` | Three examples of AI use, with the evidence used to check each |

## Setup, reset, run, test

Requires Python 3.12 or later. Commands run from the repository root.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.lock.txt   # exact versions of every dependency
.venv/bin/pip install -e . --no-deps             # installs the two commands below

.venv/bin/assistance-reset                       # create/overwrite data/assistance.db with seed data
ASSIST_STAFF_ID=staff_cb_caseworker .venv/bin/assistance-server   # start on stdio (normally a client starts it)

.venv/bin/python -m pytest                       # all tests
.venv/bin/python scripts/demo_client.py          # MCP client demonstration
```

- **Reset is separate from startup.** The server never resets data, and refuses to start if the database is missing.
- **Configuration:** `ASSIST_STAFF_ID` (required) is the caller's fixture identity. `ASSIST_DB_PATH` (optional) overrides `data/assistance.db`.
- **Client configuration:** `mcp.example.json` defines one server entry per Community Bridge role for Claude Desktop or any stdio client; replace the paths.
- **Dependencies:** `mcp==2.3.0` and `pytest==8.4.2` are pinned in `pyproject.toml` and `requirements.txt`; `requirements.lock.txt` pins every transitive package.

## Seed data and fixture identities

| Nonprofit | Case worker | Program manager | Finance | Funds |
| --- | --- | --- | --- | --- |
| Community Bridge | `staff_cb_caseworker` | `staff_cb_manager` | `staff_cb_finance` | `fund_cb_rent` $10,000.00, `fund_cb_utilities` $5,000.00 |
| Hope Kitchen | `staff_hk_caseworker` | `staff_hk_manager` | `staff_hk_finance` | `fund_hk_food` $8,000.00, `fund_hk_transport` $2,000.00 |

Each nonprofit also has three participants (`part_cb_ravi`, `part_cb_lakshmi`, `part_cb_sam`, `part_hk_maria`, `part_hk_james`, `part_hk_aisha`). All data is synthetic.

## Tools

| Tool | Who | Effect |
| --- | --- | --- |
| `list_participants`, `list_funds`, `get_fund_summary`, `get_request`, `list_requests` | Any role | Read only, own nonprofit |
| `create_request` | Case worker | New `PENDING` request; reserves nothing |
| `approve_request` | Program manager | `PENDING → APPROVED`; reserves the amount if the fund can cover it |
| `reject_request` | Program manager | `PENDING → REJECTED`; funds unchanged |
| `record_payment` | Finance | `APPROVED → PAID`; committed becomes paid, available unchanged |

Amounts are integer cents (`30000` = $300.00). Write tools return the request, `applied` (false when a retry changed nothing) and the fund's figures afterwards. Errors are MCP tool errors carrying a code: `UNAUTHENTICATED`, `FORBIDDEN`, `VALIDATION_ERROR`, `NOT_FOUND`, `INVALID_TRANSITION`, `INSUFFICIENT_FUNDS`. Input and output schemas are published through `tools/list`.

## Design in brief

- **Layers.** `service.py` holds every business rule and knows nothing about MCP; `server.py` wraps each rule as a tool. Rules are unit-tested directly, and the end-to-end tests cover the wrapper.
- **Identity.** Each tool call reads `ASSIST_STAFF_ID` from the server's own environment and looks it up in the `staff` table to get the role and nonprofit. No tool accepts a role, staff ID or nonprofit, so arguments and stored text cannot grant permissions.
- **Order of checks.** Identify → authorize role → validate → load within the caller's nonprofit → change data in one transaction. A record in another nonprofit returns `NOT_FOUND`, so its existence is not revealed.
- **Money.** Integer cents everywhere, with `CHECK` constraints. Committed, paid and available are calculated from the requests table on each read, never stored, so they cannot drift.
- **Retries.** Approve, reject and pay on a request already in that state return `applied: false` and change nothing. Create is retry-safe when the client sends a `client_request_id`.

### Competing approvals

Approval runs inside one SQLite transaction opened with `BEGIN IMMEDIATE`, which takes the database's write lock **before** the fund balance is read. A second approval, in another connection or another server process, waits for that lock (5-second busy timeout) and then reads a balance that already includes the first approval. The status update is also conditional (`WHERE status = 'PENDING'`). The lock lives in the database rather than in Python because every MCP client starts its own server process. On PostgreSQL the same design would lock the fund row with `SELECT ... FOR UPDATE`.

**How it was verified.** `tests/test_concurrency.py` approves from separate connections released together by a barrier, with the balance read slowed by 50 ms so that both would read the same balance if they could:

- two $300 approvals against $400 available, 20 runs: exactly one approved, one `INSUFFICIENT_FUNDS`, $100 left every time;
- ten $300 approvals against $1,000: exactly three approved;
- a control test replaces the transaction with a no-op and confirms the same race then overspends (−$200), showing the tests pass because of the lock and not by luck of timing;
- `test_competing_approvals_from_two_server_processes` repeats the two-way race through two real MCP server processes.

The concurrency tests were also run five extra times in a row, all passing.

## Test results

Last full run, from a clean clone with the commands above (`python -m pytest`, macOS, Python 3.12.13):

```
platform darwin -- Python 3.12.13, pytest-8.4.2, pluggy-1.7.0
rootdir: /path/to/clean-clone
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.16.0
collected 117 items

tests/test_access.py ................................                    [ 27%]
tests/test_concurrency.py .........................                      [ 48%]
tests/test_lifecycle_and_funding.py ................                     [ 62%]
tests/test_mcp_end_to_end.py ...............                             [ 75%]
tests/test_traceability.py .                                             [ 76%]
tests/test_validation_and_retries.py ............................        [100%]

============================= 117 passed in 23.52s =============================
```

No tests were skipped or left unrun. Coverage by requirement is in `TRACEABILITY.md`, which `tests/test_traceability.py` checks against `SPEC.md`.

## Time spent

| Time (IST, 18 Dec 2026) | Milestone |
| --- | --- |
| 15:36 | Specification work started (the clock) |
| 17:45 | `SPEC.md` committed, before any code |
| 17:51 | Server, business rules and tests committed |
| 17:52 | Amount-coercion fix and demo client committed |
| 17:54 | Documentation committed; clean-clone run |
| 17:55 | Test results and this timeline recorded |

Elapsed: 2 h 19 min (15:36 to 17:55), inside the 3-hour limit. The 15:36 to 17:45 window also included time spent learning MCP and concurrency concepts that was not spent on the deliverables.

After the timed session, a review of the submission led to the small fixes in `CHANGES.md` #7 and #8 (three tests added). They are in a separate commit and are not counted in the time above.

## Known limitations

- **Single SQLite file.** One write lock for the whole database serialises all writes. Fine at this scale; a multi-user deployment would move to PostgreSQL with row locks.
- **Fixture identities.** Identity comes from an environment variable chosen by whoever launches the server, which is trusted for this exercise. Production identity is described in `SPEC.md` §11 (OAuth resource server, token validation, subject → staff mapping) and not implemented.
- **Error format.** The SDK prefixes error text with `Error executing tool <name>:`; clients should look for the code in the text. Errors carry no structured payload.
- **Schema-level errors.** Type and range errors are reported with the SDK's validation message rather than `VALIDATION_ERROR` (`CHANGES.md` #1).
- **No audit log or pagination.** Actor and time of each step are stored on the request; list tools return every matching row.

## Next priorities

1. Return errors as structured content with a `code` field, so clients need not parse text.
2. Add a separate append-only audit table of every state change, including refused attempts.
3. Pagination and date filters for `list_requests`.
4. The HTTP transport with OAuth token validation as described in `SPEC.md` §11.
5. Confirm the open questions in `SPEC.md` §10 with the business, starting with the retry behaviour.
