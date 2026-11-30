# Task T11c1 — invoice trace on the real backend (wiring step 11, part 3a)

Repo: repo root, branch feat/web-merchant-ui. Read AGENTS.md (docs are the spec, contract first; never hand-edit packages/contracts-py).

## Skills
`codebase-design` and `tdd`; seams agreed, do not ask: merchant-api HTTP with fake DB/ports plus db-marked tests the reviewer runs; web: rendered components with fake fetch. Self-review, no sub-agents, do not commit.

## Task (backend and web together)
1. New route GET /m/invoices/{invoice_id}/trace (agreed with the owner; docs and contract first, decision row): the history of one invoice assembled BY CODE from existing records (ingest, jobs and bot findings, tool calls, manual entry, approvals and rejections, payment intents and results, vendor verification, escrow, audit events): time, who (readable Vietnamese name), what happened, evidence to open. No LLM text invented, no raw codes or ids in display strings; tenant checks; roles as for the invoice detail. Web: the trace section (RightPane, core.traceOf) uses it.

## UI checklist (every item was a real verifier blocker in earlier batches; check each screen you touch and state pass/fail)
- Every number, status and sentence comes from the backend. A failed or loading read never shows 0, "none" or an empty list; loading, error (with working retry) and empty are distinct.
- Read errors say the data could not be loaded; write errors with unknown outcome say so and recover with the same Idempotency-Key; 4xx show the server's Vietnamese reason; no raw codes, ids or English internals.
- Controls appear only for roles the docs allow (owner, accountant, store_manager); try all three.
- No double submit; a hung request does not lock the screen; unsent input survives errors and session expiry for the same user only.
- Works under React StrictMode, after reload and when switching panes quickly; late responses never land on another item.
- 900–1920 px with the right pane open: no horizontal page scroll, money and badges never break, only intended containers scroll (never scrollIntoView).
- Money via the existing vnd formatter; dates in Vietnam time.
- Strictly no tags, codes, ids or enum words on screen (reason codes, ULIDs, tool or bot ids, statuses, error codes, XML-like tags), also inside model answers, tables, tooltips, exports and errors: use Vietnamese labels. Every claim shows readable evidence (which document, which source, when). Flow: the next useful action is one obvious click away.

## Notes
- You have no Docker: when you add or change db-marked tests, build their data with the existing ingest helpers (seeded_db has no invoices for the tenant) and check them against the real migrations so they pass first time.
- Never rewrite business data or user input when filtering codes (see the rule in apps/web/src/lib/display-text.ts).
- Never blank a screen on background refetch.

## Change guards (owner, 30/11: "sửa chỗ này hỏng chỗ kia")
- Do not remove, rename or hide any existing visible element, label, button, route or screen unless this task says so. List every removal in the report with the reason.
- Before changing a shared function or component (display-text filter, formatters, App, RightPane, Sidebar, api clients), grep every caller, list them in the report, and add a test proving an unaffected caller still behaves the same.
- Never delete or loosen an existing assertion to make a test pass. Every removed or weakened assertion (unit, db, e2e) goes in the report with the reason; the reviewer reads each one.
- Report a "touched but not intended to change" list: screens and modules you edited outside the task, and how you checked them.
- Changing a shared file in contracts/schemas (used by internal-api and agent-runtime) changes what agents receive and breaks replay cassettes: run `uv run --all-packages pytest -q services/agent-runtime/tests/test_replay_brd14.py` and keep the internal payload unchanged unless the task says otherwise.

## Gates (report with output tail)
Failing-then-passing test per item; make contracts clean; pytest tests/contract, non-db core tests and services/agent-runtime/tests/test_replay_brd14.py; cd apps/web && npx tsc -b --noEmit && npx vitest run --maxWorkers=6 && npm run lint (no new warnings); update affected e2e specs (you cannot run them; intercept every business write in them); git diff --check. No new dependencies, no docker, no network, leave untracked drafts alone. Report under 400 words: item -> file:line -> test; checklist results; decisions to confirm.
