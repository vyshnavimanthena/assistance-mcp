# AI-assisted workflow

I used Claude (in Claude Code) throughout: to analyse the brief, draft the specification, write code and tests, and investigate failures. I treated its output as a draft, and checked each piece against something independent of the AI: the brief's text, the installed library's source, or a test run. Three examples follow; each correction happened as described.

## 1. Requirements and specification

**Context and prompt.** I gave Claude the take-home brief and asked it to explain the problem end to end and then write "a document of all how we gonna solve" it before any code.

**Suggestion.** It proposed numbered rules (now R1–R18), a full state × action table, and ten open questions with working assumptions. The most important judgement call: the brief says payment "can succeed only once" and must prevent "duplicate financial effects". Claude proposed that a repeated approve, reject or pay should succeed with `applied: false` rather than fail, so that a network retry is safe while the money still moves once.

**Independent check and correction.** I compared each rule with the brief line by line, starting with its own example ($300 against $10,000 → $9,700 available, then $300 paid, $0 committed). The retry interpretation is recorded as the first open question in `SPEC.md` §10, because the brief can be read either way. Review of the AI's draft test plan caught an arithmetic slip: it said the role tests had "three allowed pairs, nine refused". Three roles × four write actions is twelve pairs, and the brief allows four of them (case worker creates, manager approves and rejects, finance pays), so it is four allowed and eight refused. That is what `test_access::test_role_matrix` checks.

## 2. Implementation planning and coding

**Context and prompt.** The first plan, written from general knowledge, said to build the server with the Python SDK's `FastMCP` class. Before coding I asked Claude to install and pin the SDK and confirm the API.

**Suggestion and correction.** PyPI's latest `mcp` was 2.3.0. In that version `mcp/server/fastmcp.py` exists only to raise `ModuleNotFoundError: ... FastMCP was renamed to MCPServer`. The plan was changed to `from mcp.server import MCPServer`, and the error mechanism was read from the installed source (`mcp/server/mcpserver/exceptions.py`, `ToolError`).

**Independent check.** A one-tool practice server and client run against the pinned SDK showed: input and output schemas generated from type hints; a `ToolError` arriving as `is_error: True` with the SDK's `Error executing tool <name>:` prefix (recorded as `CHANGES.md` #3); a non-integer amount refused by the schema before my code ran; and log lines on stderr only. The real server follows that pattern, and the approval transaction code was reviewed against R7/R8 (lock taken before the balance read; `WHERE status = 'PENDING'` on the update).

## 3. Debugging and verification

**Context.** After all 109 tests passed, I had Claude probe the running server over MCP with awkward amount values that the tests had not covered: `30000.0`, `"30000"` and `true`.

**Finding.** `true` was saved as a request for **1 cent**, and `"30000"` was accepted as 30000. The service layer explicitly rejects booleans and strings, but the MCP SDK's default (lax) Pydantic validation had already converted them to integers before the service saw them. Claude's suggested fix was `Field(strict=True)` on `amount_cents`.

**Independent check.** Added `True`, `"30000"`, `30000.0` and `None` to `test_schema_rejects_invalid_amounts_through_mcp`. With the fix temporarily reverted (`git stash`), exactly those three new cases failed; with the fix, all passed. Recorded as `CHANGES.md` #2, commit `fa0a153`.

**Also corrected: an AI-written test that was wrong.** The first version of `test_stdout_carries_only_protocol_messages` sent all messages and closed the server's stdin at once; the reply to the tool call never arrived. Running the server by hand showed it answered when stdin stayed open for three seconds, and dropped the in-flight call when stdin closed immediately. The server was correct and the test was not, so the test now keeps stdin open until the reply arrives.
