# Requirement → implementation → test

Requirements are defined in `SPEC.md` section 4. `tests/test_traceability.py` fails if a requirement is missing from this table or from the tests. Code paths are under `src/assistance/`; test files are under `tests/`.

| Req | Rule (short) | Implementation | Tests |
| --- | --- | --- | --- |
| R1 | Case worker creates a PENDING request; no money reserved | `service.create_request`, `_require_own_participant`, `_require_own_fund` | `test_lifecycle_and_funding::test_business_case_example_300_on_10000`, `test_access::test_cannot_create_against_other_nonprofit_records`, `test_validation_and_retries::test_unknown_participant_or_fund` |
| R2 | Only PENDING→APPROVED, PENDING→REJECTED, APPROVED→PAID | status checks in `approve_request`, `reject_request`, `record_payment`; `WHERE status = ...` in each UPDATE; `CHECK` on `requests.status` (`db.SCHEMA`) | `test_lifecycle_and_funding::test_forbidden_transitions` (all six forbidden pairs) |
| R3 | No edits after submission | No update tool or function exists; UPDATEs touch only status and actor/time columns | `test_lifecycle_and_funding::test_requests_have_no_edit_operation` |
| R4 | Repeating an action is a no-op with `applied: false` | `applied = False` branches in the three transition functions | `test_repeated_approval_changes_nothing`, `test_payment_retry_takes_effect_once`, `test_repeated_rejection_changes_nothing`, `test_concurrency::test_status_guard_refuses_a_stale_read` |
| R5 | Positive integer cents, USD | `_require_amount`; `Field(strict=True, ge=1)` on `amount_cents` (`server.py`); `INTEGER` + `CHECK` columns; `models.cents_to_display` | `test_validation_and_retries::test_invalid_create_inputs_save_nothing`, `test_money_display_is_exact`, `test_mcp_end_to_end::test_schema_rejects_invalid_amounts_through_mcp` |
| R6 | committed / paid / available derived from requests | `service._fund_figures` (one `SUM ... CASE` query) | `test_business_case_example_300_on_10000`, `test_pending_requests_reserve_nothing`, `test_paid_money_stays_spent` |
| R7 | Approve only if amount ≤ available, else INSUFFICIENT_FUNDS | `approve_request` balance check | `test_insufficient_funds_leaves_request_pending`, `test_approval_of_exactly_the_available_amount_succeeds` |
| R8 | Check and reservation are atomic | `db.immediate_transaction` (`BEGIN IMMEDIATE`) around read + UPDATE in `approve_request`; busy timeout 5 s | `test_concurrency` (2-way ×20, 10-way, lock-removed control, stale-read status guard), `test_mcp_end_to_end::test_competing_approvals_from_two_server_processes` |
| R9 | Rejection leaves funds unchanged | `reject_request` changes status only | `test_reject_leaves_fund_unchanged` |
| R10 | Payment is full amount, once; committed → paid | `record_payment`; `_fund_figures` | `test_business_case_example_300_on_10000`, `test_payment_retry_takes_effect_once`, `test_mcp_end_to_end::test_full_workflow_across_three_roles` |
| R11 | Identity from `ASSIST_STAFF_ID`, resolved on the server | `identity.current_caller`, `identity.resolve_caller`; `server._call` | `test_access::test_missing_or_unknown_identity_is_rejected`, `test_identity_resolves_role_and_nonprofit_on_the_server`, `test_mcp_end_to_end::test_missing_or_unknown_identity_through_mcp` |
| R12 | Role permissions | `permissions.PERMISSIONS`, `permissions.authorize` (first line of every service function) | `test_access::test_role_matrix` (12 role × action pairs), `test_every_role_can_read` |
| R13 | Nonprofit boundary; other nonprofit = NOT_FOUND | `nonprofit_id = ?` in every query (`_load_request`, `_require_own_*`, list functions) | `test_access::test_other_nonprofit_gets_not_found`, `test_lists_only_show_own_nonprofit`, `test_mcp_end_to_end::test_wrong_role_and_other_nonprofit_through_mcp` |
| R14 | Arguments and stored text grant nothing | No tool takes identity arguments; text stored as data | `test_access::test_text_in_purpose_grants_nothing`, `test_no_tool_accepts_identity_arguments` |
| R15 | Validate first; failures change nothing | Validation before the transaction; rollback in `immediate_transaction` | `snapshot()` equality in every failure test, e.g. `test_forbidden_transitions`, `test_role_matrix`, `test_invalid_create_inputs_save_nothing` |
| R16 | Schemas and structured results | Pydantic models in `models.py` → output schemas; annotated parameters → input schemas | `test_mcp_end_to_end::test_tools_are_discoverable_with_schemas` |
| R17 | Local SQLite; separate reset command | `db.py`; `seed.reset` / `assistance-reset`; server exits if the database is missing | `test_validation_and_retries::test_reset_restores_seed_data` |
| R18 | Logs on stderr only | `logging.basicConfig(stream=sys.stderr)` in `server.main` | `test_mcp_end_to_end::test_stdout_carries_only_protocol_messages` |

## Acceptance criteria → tests

| Criterion | Test |
| --- | --- |
| A1–A3 | `test_business_case_example_300_on_10000`; through MCP: `test_full_workflow_across_three_roles` |
| A4 | `test_repeated_approval_changes_nothing` |
| A5 | `test_payment_retry_takes_effect_once` |
| A6 | `test_reject_leaves_fund_unchanged` |
| A7, A8 | `test_forbidden_transitions` |
| A9 | `test_two_competing_approvals_never_overspend`, `test_ten_competing_approvals_exactly_three_fit`, `test_competing_approvals_from_two_server_processes` |
| A10 | `test_insufficient_funds_leaves_request_pending` |
| A11, A12 | `test_role_matrix` |
| A13 | `test_other_nonprofit_gets_not_found` |
| A14 | `test_cannot_create_against_other_nonprofit_records` |
| A15 | `test_missing_or_unknown_identity_is_rejected`, `test_missing_or_unknown_identity_through_mcp` |
| A16 | `test_invalid_create_inputs_save_nothing`, `test_schema_rejects_invalid_amounts_through_mcp` |
| A17 | `test_text_in_purpose_grants_nothing` |
| A18 | `test_retried_create_with_same_client_request_id_returns_original` |
| A19 | `test_tools_are_discoverable_with_schemas` |
