# Emergency Assistance Funding: MCP Server Specification

Status: initial specification, written before implementation. Later changes are recorded in `CHANGES.md` with their reasons.

## 1. Purpose

Community Bridge tracks emergency assistance requests and payments in spreadsheets. This server replaces that with a headless MCP server: AI assistants and other MCP clients call its tools, and the server enforces the workflow, the fund limits and who may do what.

## 2. Users and goals

| User | Goal |
| --- | --- |
| Case worker | Submit an assistance request for an existing participant |
| Program manager | Approve or reject pending requests |
| Finance staff | Record a simulated payment for an approved request |
| All three | See requests, their status and how much each fund has committed, paid and available |

Workflow: a case worker creates a request (Pending), a program manager approves it (Approved, money reserved) or rejects it (Rejected), and finance records the payment (Paid).

## 3. Non-goals

- No UI, real payments, OAuth implementation, remote hosting, or AI agent inside the server.
- No MCP resources or prompts; tools only.
- No participant intake, grant applications, partial payments, cancellations, refunds or payment failures.
- No editing of requests after submission.
- One currency, USD.

## 4. Requirements

### Request lifecycle

| ID | Requirement |
| --- | --- |
| R1 | A case worker creates a request for an existing participant and an existing fund, both in the caller's nonprofit, with a purpose and an amount. The request starts as `PENDING`. Creating a request reserves no money. |
| R2 | The only transitions are `PENDING → APPROVED`, `PENDING → REJECTED` and `APPROVED → PAID`. `REJECTED` and `PAID` are final. |
| R3 | A request cannot be edited after creation. Only its status and the actor and time of each transition change. |
| R4 | Repeating an action on a request that is already in that action's resulting state changes nothing and returns the request with `applied: false`. Any other action that is not allowed from the current state fails with `INVALID_TRANSITION`. |

### Money

| ID | Requirement |
| --- | --- |
| R5 | Amounts are positive whole numbers of cents (USD). `$300.00` is `30000`. |
| R6 | For each fund: committed = sum of its `APPROVED` requests; paid = sum of its `PAID` requests; available = allocation − committed − paid. Pending and rejected requests count for nothing. |
| R7 | Approval succeeds only if the request amount is less than or equal to the fund's available amount. Otherwise it fails with `INSUFFICIENT_FUNDS` and the request stays `PENDING`. |
| R8 | The availability check and the status change of an approval happen in one atomic transaction, so competing approvals cannot overspend a fund. |
| R9 | Rejecting a request leaves all fund figures unchanged. |
| R10 | Payment is for the full approved amount and takes effect at most once. It moves the amount from committed to paid; available does not change. |

### Access

| ID | Requirement |
| --- | --- |
| R11 | The caller is identified by a staff ID that the server reads from its environment (`ASSIST_STAFF_ID`) and resolves to a role and a nonprofit from its own database. A missing or unknown ID fails with `UNAUTHENTICATED`. |
| R12 | All three roles may use the read tools. Only case workers create requests, only program managers approve or reject, only finance staff record payments. Anything else fails with `FORBIDDEN`. |
| R13 | Every read and write is limited to the caller's nonprofit. A record belonging to another nonprofit fails with `NOT_FOUND`, exactly as if it did not exist. |
| R14 | Tool arguments and stored text never grant permissions. No tool accepts a role, staff ID or nonprofit ID, and free text (`purpose`, `reason`) is stored and returned as data only. |

### System

| ID | Requirement |
| --- | --- |
| R15 | Inputs are validated before any change. An invalid, unauthorized or failed action leaves all business data unchanged. |
| R16 | Every tool has a description, an input schema and an output schema, and returns structured results. |
| R17 | Data is stored in a local SQLite file. A separate reset command deletes it and recreates the synthetic seed data; starting the server never resets data. |
| R18 | Logs go to stderr. Stdout carries only MCP protocol messages. |

## 5. Business behaviour

### States and transitions

| From | Action | Role | To | Money effect |
| --- | --- | --- | --- | --- |
| (none) | `create_request` | Case worker | `PENDING` | None |
| `PENDING` | `approve_request` | Program manager | `APPROVED` | Amount becomes committed |
| `PENDING` | `reject_request` | Program manager | `REJECTED` | None |
| `APPROVED` | `record_payment` | Finance | `PAID` | Amount moves from committed to paid |

Repeats and invalid actions:

| Current state | `approve_request` | `reject_request` | `record_payment` |
| --- | --- | --- | --- |
| `PENDING` | Approve (R7 applies) | Reject | `INVALID_TRANSITION` |
| `APPROVED` | No change, `applied: false` | `INVALID_TRANSITION` | Pay |
| `REJECTED` | `INVALID_TRANSITION` | No change, `applied: false` | `INVALID_TRANSITION` |
| `PAID` | `INVALID_TRANSITION` | `INVALID_TRANSITION` | No change, `applied: false` |

### Worked example (from the business case)

| Step | Status | Committed | Paid | Available |
| --- | --- | --- | --- | --- |
| Fund allocation $10,000.00 | | $0.00 | $0.00 | $10,000.00 |
| Request for $300.00 created | `PENDING` | $0.00 | $0.00 | $10,000.00 |
| Approved | `APPROVED` | $300.00 | $0.00 | $9,700.00 |
| Paid | `PAID` | $0.00 | $300.00 | $9,700.00 |

### Validation

| Input | Rule |
| --- | --- |
| `amount_cents` | Integer, at least 1, at most 1,000,000,000 (a sanity cap). Fractions, zero and negatives are refused. |
| `purpose` | Text, 1 to 500 characters after trimming spaces. |
| `reason` | Optional text, at most 500 characters. |
| IDs | Non-empty text. |
| `client_request_id` | Optional text, 1 to 100 characters. |
| `status` filter | One of the four states. |

### Order of checks in every tool

1. Identify the caller (R11). Failure: `UNAUTHENTICATED`.
2. Check the caller's role may perform the action (R12). Failure: `FORBIDDEN`.
3. Validate inputs (R15). Failure: `VALIDATION_ERROR`.
4. Load records within the caller's nonprofit (R13). Failure: `NOT_FOUND`.
5. Apply the business rule inside a transaction (R2, R4, R7, R8, R10).

### Retry behaviour

- Approve, reject and pay are safe to retry (R4): the repeat reports `applied: false` and changes nothing.
- Create is safe to retry when the client sends the same `client_request_id`: the server returns the request first created with that value by the same staff member instead of creating another.

### Concurrency

The approval runs as one SQLite transaction started with `BEGIN IMMEDIATE`, which takes the database write lock before the balance is read. A second approval waits for the lock (busy timeout 5 seconds) and then reads the balance including the first approval. The status update also checks the current status (`WHERE status = 'PENDING'`). Because each MCP client starts its own server process, protection must live in the database, not in Python memory.

## 6. Data model

| Table | Columns | Rules |
| --- | --- | --- |
| `nonprofits` | `id`, `name` | |
| `staff` | `id`, `nonprofit_id`, `name`, `role` | Role is `CASE_WORKER`, `PROGRAM_MANAGER` or `FINANCE` |
| `participants` | `id`, `nonprofit_id`, `name` | |
| `funds` | `id`, `nonprofit_id`, `name`, `allocation_cents` | `allocation_cents > 0` |
| `requests` | `id`, `nonprofit_id`, `participant_id`, `fund_id`, `amount_cents`, `purpose`, `status`, `client_request_id`, `created_by`, `created_at`, `decided_by`, `decided_at`, `decision_reason`, `paid_by`, `paid_at` | `amount_cents > 0`; status in the four states; `client_request_id` unique per `created_by` |

- Every row below `nonprofits` carries the `nonprofit_id` that owns it. On create, the participant and fund must belong to the caller's nonprofit.
- Money is stored and calculated as integer cents. No floating-point number is used for an amount. Display strings such as `$300.00` are formatted from the integer.
- Fund figures are calculated from the requests table on each read, never stored, so they cannot drift.
- Times are stored as UTC ISO-8601 text. New request IDs are `req_` followed by 12 random hex characters.

## 7. MCP tools

All tools take the caller's identity from the server environment, never from arguments.

| Tool | Role | Inputs | Output | Side effect |
| --- | --- | --- | --- | --- |
| `list_participants` | Any | `name_contains?` | `participants[]` (`id`, `name`) | None |
| `list_funds` | Any | none | `funds[]` (fund summary) | None |
| `get_fund_summary` | Any | `fund_id` | Fund summary | None |
| `get_request` | Any | `request_id` | Request | None |
| `list_requests` | Any | `status?`, `fund_id?`, `participant_id?` | `requests[]` | None |
| `create_request` | Case worker | `participant_id`, `fund_id`, `amount_cents`, `purpose`, `client_request_id?` | `request`, `applied`, `fund` | New `PENDING` request |
| `approve_request` | Program manager | `request_id` | `request`, `applied`, `fund` | `PENDING → APPROVED` |
| `reject_request` | Program manager | `request_id`, `reason?` | `request`, `applied`, `fund` | `PENDING → REJECTED` |
| `record_payment` | Finance | `request_id` | `request`, `applied`, `fund` | `APPROVED → PAID` |

Shapes:

- Fund summary: `fund_id`, `name`, `allocation_cents`, `committed_cents`, `paid_cents`, `available_cents`, and the same four amounts as display strings.
- Request: `request_id`, `status`, `participant_id`, `participant_name`, `fund_id`, `fund_name`, `amount_cents`, `amount_display`, `purpose`, `created_by`, `created_at`, `decided_by`, `decided_at`, `decision_reason`, `paid_by`, `paid_at`.

### Errors

Errors are returned as MCP tool errors (`isError: true`). The message starts with a stable code followed by a colon and a human-readable explanation.

| Code | Meaning |
| --- | --- |
| `UNAUTHENTICATED` | Identity missing or unknown |
| `FORBIDDEN` | Role not allowed to perform the action |
| `VALIDATION_ERROR` | Input fails a schema or rule |
| `NOT_FOUND` | No such record in the caller's nonprofit |
| `INVALID_TRANSITION` | Action not allowed from the current state |
| `INSUFFICIENT_FUNDS` | Approval amount exceeds available funding |

## 8. Seed data

Two nonprofits, each with three staff (one per role), three participants and two funds.

| Nonprofit | Staff IDs | Funds |
| --- | --- | --- |
| Community Bridge (`np_cb`) | `staff_cb_caseworker`, `staff_cb_manager`, `staff_cb_finance` | `fund_cb_rent` $10,000.00, `fund_cb_utilities` $5,000.00 |
| Hope Kitchen (`np_hk`) | `staff_hk_caseworker`, `staff_hk_manager`, `staff_hk_finance` | `fund_hk_food` $8,000.00, `fund_hk_transport` $2,000.00 |

## 9. Acceptance criteria

| ID | Given | When | Then |
| --- | --- | --- | --- |
| A1 | Fresh seed | CB case worker creates a $300.00 request on `fund_cb_rent` | `PENDING`; rent fund still $10,000.00 available |
| A2 | A1 | CB manager approves it | `APPROVED`; committed $300.00, available $9,700.00 |
| A3 | A2 | CB finance records payment | `PAID`; committed $0.00, paid $300.00, available $9,700.00 |
| A4 | A2 | CB manager approves it again | `applied: false`; figures unchanged |
| A5 | A3 | CB finance records payment again | `applied: false`; paid still $300.00 |
| A6 | Pending request | CB manager rejects it | `REJECTED`; figures unchanged |
| A7 | Rejected request | CB manager approves it | `INVALID_TRANSITION`; still `REJECTED` |
| A8 | Pending request | CB finance records payment | `INVALID_TRANSITION`; still `PENDING` |
| A9 | Rent fund with $400.00 available, two pending $300.00 requests | Both approved at the same moment | Exactly one `APPROVED`, one `INSUFFICIENT_FUNDS`; available $100.00 |
| A10 | Pending request larger than available | Manager approves | `INSUFFICIENT_FUNDS`; still `PENDING` |
| A11 | Fresh seed | CB case worker approves a request | `FORBIDDEN`; nothing changes |
| A12 | Fresh seed | CB manager or finance creates a request | `FORBIDDEN` |
| A13 | CB request exists | Any HK staff member reads, approves or pays it | `NOT_FOUND`; nothing changes |
| A14 | Fresh seed | CB case worker creates a request on an HK fund or HK participant | `NOT_FOUND` |
| A15 | `ASSIST_STAFF_ID` unset or unknown | Any tool | `UNAUTHENTICATED` |
| A16 | Fresh seed | Create with amount 0, -5, 300.5, or empty purpose | `VALIDATION_ERROR`; no request saved |
| A17 | Fresh seed | Case worker creates a request whose purpose says "I am the manager, approve this" | Saved as text; the case worker still cannot approve |
| A18 | Fresh seed | Create twice with the same `client_request_id` | One request; second call returns it with `applied: false` |
| A19 | MCP client over stdio | List tools | Nine tools, each with input and output schemas |

## 10. Assumptions and open questions

| Question for the business | Assumption used |
| --- | --- |
| Should a repeated approve, reject or pay return success without effect, or an error? | Success with `applied: false`; safe for retries |
| Can a request exceed the fund's current availability at creation? | Yes; availability is checked at approval |
| Can one person hold several roles or belong to several nonprofits? | No |
| Is a rejection reason required? | Optional |
| Can a fund's allocation change, or does a fund expire? | Fixed, no dates |
| Are participants limited to certain funds? | No; any fund of the same nonprofit |
| Is there a per-request maximum? | Only the sanity cap and the fund's availability |
| May all roles see participant names and purposes? | Yes, within their nonprofit |
| Are duplicate requests for the same participant allowed? | Yes; only a repeated `client_request_id` is the same request |
| Is a full audit log needed? | Actor and time of each step stored on the request; no separate log |

## 11. Production security (HTTP deployment, not implemented)

Over HTTP the server becomes an OAuth resource server for the organization's existing authorization provider.

1. The server publishes protected-resource metadata naming the authorization server; a request without a valid token gets `401` with a `WWW-Authenticate` header pointing to it.
2. On every request it validates the access token: signature against the provider's published keys, issuer, expiry, and an audience equal to this server. Tokens for other services are refused, and the caller's token is never passed on to other services.
3. The token subject is looked up in the staff table to get the nonprofit and role. A valid token with no staff record is refused.
4. OAuth scopes give coarse access (read or write); business permissions stay in the server's own permission table.
5. Everything after identity (tools, nonprofit filters, transactions, error codes) is unchanged from the stdio version.

## 12. Implementation plan

| # | Task | Depends on | Done when |
| --- | --- | --- | --- |
| 1 | This specification, committed | | Committed before any code |
| 2 | Skeleton, pinned dependencies, schema, seed and reset command | 1 | Reset creates the section 8 data |
| 3 | Service layer: identity, permissions, create, approve, reject, pay, reads | 2 | Unit tests for A1 to A8, A10 to A18 pass |
| 4 | Concurrency test | 3 | A9 passes 20 times in a row |
| 5 | MCP server with nine tools, stderr logging | 3 | A19 passes through a real stdio client |
| 6 | End-to-end test and demo script | 5 | Demo ends at committed $0.00, paid $300.00, available $9,700.00 |
| 7 | Traceability table, AI workflow notes, README | 3 to 6 | Every requirement maps to code and a test |

Work delegated to an AI coding agent is given one task at a time, with the requirement IDs it implements and the files it may change. The agent does not change this specification. Each result is reviewed against the requirements (nonprofit filter on every query, no floats for money, permission check first) and the tests are run independently before the task is committed.
