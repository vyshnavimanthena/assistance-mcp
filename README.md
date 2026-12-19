# Emergency Assistance Funding: MCP server

A headless MCP server for Community Bridge's assistance requests. Case workers submit requests, program managers approve or reject them, finance records simulated payments, and every role can read requests and fund figures. The server enforces the money rules, roles and nonprofit boundaries.

`SPEC.md` is the specification, committed before any code (`f7fb4f3`). `CHANGES.md` records later changes, `TRACEABILITY.md` maps requirements to code and tests, and `AI_WORKFLOW.md` gives three examples of AI use.

## Setup, reset, run, test

Python 3.12 or later, from the repository root:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.lock.txt   # exact versions of every dependency
.venv/bin/pip install -e . --no-deps             # installs the two commands below

.venv/bin/assistance-reset                       # create/overwrite data/assistance.db with seed data
ASSIST_STAFF_ID=staff_cb_caseworker .venv/bin/assistance-server   # stdio server (normally started by a client)

.venv/bin/python -m pytest                       # all tests
.venv/bin/python scripts/demo_client.py          # MCP client demonstration
```

The server never resets data and refuses to start without a database. `ASSIST_STAFF_ID` (required) is the caller's fixture identity; `ASSIST_DB_PATH` (optional) overrides the database file. `mcp.example.json` has one client entry per Community Bridge role. Dependencies are pinned in `pyproject.toml`, `requirements.txt` and `requirements.lock.txt`.

## Seed data

| Nonprofit | Case worker | Program manager | Finance | Funds |
| --- | --- | --- | --- | --- |
| Community Bridge | `staff_cb_caseworker` | `staff_cb_manager` | `staff_cb_finance` | `fund_cb_rent` $10,000.00, `fund_cb_utilities` $5,000.00 |
| Hope Kitchen | `staff_hk_caseworker` | `staff_hk_manager` | `staff_hk_finance` | `fund_hk_food` $8,000.00, `fund_hk_transport` $2,000.00 |

Each nonprofit has three synthetic participants (`part_cb_ravi`, `part_cb_lakshmi`, `part_cb_sam`, `part_hk_maria`, `part_hk_james`, `part_hk_aisha`).

## Tools

| Tool | Who | Effect |
| --- | --- | --- |
| `list_participants`, `list_funds`, `get_fund_summary`, `get_request`, `list_requests` | Any role | Read only, own nonprofit |
| `create_request` | Case worker | New `PENDING` request; reserves nothing |
| `approve_request` | Program manager | `PENDING → APPROVED`; reserves the amount if the fund can cover it |
| `reject_request` | Program manager | `PENDING → REJECTED`; funds unchanged |
| `record_payment` | Finance | `APPROVED → PAID`; committed becomes paid, available unchanged |

Amounts are integer cents (`30000` = $300.00). Write tools return the request, `applied` (false when a retry changed nothing) and the fund's figures. Errors carry one of six codes listed in `SPEC.md` §7.

## Design in brief

Business rules live in `service.py`, which knows nothing about MCP; `server.py` wraps each rule as a tool. The caller's identity comes from the server's environment and is looked up in the `staff` table; no tool accepts a role, staff ID or nonprofit, so arguments and stored text cannot grant permissions. Another nonprofit's record returns `NOT_FOUND`. Fund totals are calculated from the requests on every read, never stored.

### Competing approvals

Approval runs in one SQLite transaction opened with `BEGIN IMMEDIATE`, which takes the write lock **before** the balance is read. A second approval, from any connection or server process, waits (5-second timeout) and then sees a balance that already includes the first. The update is also conditional on the old status. The lock lives in the database because each MCP client starts its own server process; on PostgreSQL this would be `SELECT ... FOR UPDATE`.

**Verified by** `tests/test_concurrency.py`: approvals released together by a barrier, with the balance read slowed by 50 ms. Two $300 approvals against $400 give exactly one approval in all 20 runs; ten against $1,000 give exactly three. A control test removes the lock and the same race overspends, so the tests pass because of the lock, not timing. An end-to-end test repeats the race across two real server processes.

## Test results

Last full run, from a clean clone with the commands above (macOS, Python 3.12.13):

```
collected 117 items

tests/test_access.py ................................                    [ 27%]
tests/test_concurrency.py .........................                      [ 48%]
tests/test_lifecycle_and_funding.py ................                     [ 62%]
tests/test_mcp_end_to_end.py ...............                             [ 75%]
tests/test_traceability.py .                                             [ 76%]
tests/test_validation_and_retries.py ............................        [100%]

============================= 117 passed in 23.52s =============================
```

No tests were skipped or left unrun. `tests/test_traceability.py` checks that every requirement in `SPEC.md` appears in `TRACEABILITY.md` and the tests.

## Time spent

2 h 19 min, 15:36 to 17:55 IST on 18 Dec 2026, including time spent learning MCP and concurrency concepts: specification committed at 17:45, implementation and tests at 17:51, documentation at 17:54. Small fixes from a later self-review (`CHANGES.md` #7, #8) are in a separate commit and not counted.

## Known limitations

- One SQLite file: a single write lock serialises all writes. A multi-user deployment would use PostgreSQL row locks.
- Identity comes from a trusted environment variable; production OAuth (`SPEC.md` §11) is not implemented.
- Errors are text prefixed by the SDK (`Error executing tool <name>:`), with no structured payload; schema-level type errors use the SDK's message (`CHANGES.md` #1).
- No audit log or pagination.

## Next priorities

1. Structured errors with a `code` field.
2. An append-only audit table, including refused attempts.
3. Pagination and date filters for `list_requests`.
4. HTTP transport with OAuth token validation (`SPEC.md` §11).
5. Confirm the open questions in `SPEC.md` §10 with the business, starting with retry behaviour.
