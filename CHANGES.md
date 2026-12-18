# Changes to the specification

The initial specification is commit `f7fb4f3` (`SPEC.md`), made before any code. Changes found necessary during implementation are listed here rather than rewritten into it.

| # | Change | Reason |
| --- | --- | --- |
| 1 | Type and range errors on tool inputs (e.g. `amount_cents: 0`, `"abc"`, `true`) are refused by the MCP SDK's input-schema validation, before identity is checked. The message is the SDK's validation text, not `VALIDATION_ERROR`. The service layer still validates and returns `VALIDATION_ERROR` for anything that reaches it. | The limits belong in the published input schema so AI clients can see them. The outcome required by R15 is unchanged: the call fails and nothing is written. |
| 2 | `amount_cents` is declared strict in the input schema. | In a probe of the running server, the SDK's default (lax) validation turned `true` into 1 cent and `"30000"` into 30000 before our checks ran; `true` saved a $0.01 request. Strict mode refuses anything that is not a JSON integer. Covered by `test_schema_rejects_invalid_amounts_through_mcp`. |
| 3 | Error text is `Error executing tool <name>: <CODE>: <message>`, not starting with the code. | The SDK adds the prefix to every tool error. The code still appears verbatim, and the result is flagged `isError: true`. |
| 4 | Reusing a `client_request_id` with different details fails with `VALIDATION_ERROR`. | The specification only covered an identical retry. Returning the old request for a different payload would hide a client bug. |
| 5 | Request results also include `client_request_id`. | Lets a client confirm which retry key a request was created with. |
| 6 | The server refuses to start if the database file does not exist, and tells the operator to run `assistance-reset`. | Otherwise SQLite would create an empty file and every tool would fail with an unclear error. Startup still never resets data (R17). |
