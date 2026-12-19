# AI-assisted workflow

I used Claude (in Claude Code) to analyse the brief, draft the specification, write code and tests, and investigate failures. I treated its output as a draft and checked each piece against something independent: the brief, the installed library's source, or a test run.

## 1. Requirements and specification

**Prompt.** I gave Claude the brief and asked for "a document of all how we gonna solve" it before any code.

**Suggestion.** Numbered rules (R1–R18), a state × action table and ten open questions. The key judgement: a repeated approve, reject or pay should succeed with `applied: false` rather than fail, so a network retry is safe while money still moves once.

**Check and correction.** I compared each rule with the brief, starting with its $300 / $10,000 example. The retry interpretation is recorded as an open question in `SPEC.md` §10. Reviewing the draft test plan caught a slip: it said the role tests had "three allowed pairs, nine refused", but three roles × four write actions with the brief's permissions is four allowed and eight refused. `test_access::test_role_matrix` checks that.

## 2. Implementation planning and coding

**Prompt.** The first plan used the Python SDK's `FastMCP` class. Before coding I asked Claude to install and pin the SDK and confirm the API.

**Correction.** In `mcp` 2.3.0, `mcp/server/fastmcp.py` only raises `FastMCP was renamed to MCPServer`. The plan switched to `from mcp.server import MCPServer`, and the error class (`ToolError`) was read from the installed source.

**Check.** A one-tool practice server and client against the pinned SDK confirmed generated schemas, how tool errors arrive (`is_error: True` with an SDK prefix, `CHANGES.md` #3), and logs on stderr only. The approval code was then reviewed against R7/R8: lock taken before the balance read, conditional update.

## 3. Debugging and verification

**Prompt.** After all 109 tests passed, I had Claude probe the running server with amounts the tests had not covered: `30000.0`, `"30000"` and `true`.

**Finding.** `true` was saved as a **1-cent** request and `"30000"` was accepted: the SDK's lax validation converted them before my checks ran. Claude suggested `Field(strict=True)` on `amount_cents`.

**Check.** I added those values to `test_schema_rejects_invalid_amounts_through_mcp`. With the fix reverted (`git stash`), exactly the three new cases failed; with it, all passed (`CHANGES.md` #2, commit `fa0a153`).

**Also corrected:** an AI-written test that closed the server's stdin immediately never received its reply. A manual run showed the server answered when stdin stayed open, so the test was wrong, not the server; it now waits for the reply.
