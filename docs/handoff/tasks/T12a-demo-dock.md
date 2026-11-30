# Task T12a — demo dock on the real backend, demo reset (wiring step 12, part 1)

Repo root of PayMatch, branch feat/web-merchant-ui. Read AGENTS.md (docs are the spec, contract first; never hand-edit packages/contracts-py). Owner decision 5A (29/11): after a demo reset the inbox is EMPTY; the presenter sends the scenarios one by one from the demo dock and the agents process each live.

## Skills
`codebase-design` and `tdd`; seams agreed, do not ask: merchant-api HTTP with fake DB/ports plus db-marked tests the reviewer runs; sim-world route tests; web: rendered components with fake fetch. Self-review, no sub-agents, do not commit.

## Task
1. POST /m/demo:reset exactly as docs/05-api/merchant-api.md (DEMO_MODE only, owner only, not mounted otherwise, DEMO_RESET_DATABASE_URL credentials only in demo per services/core/src/core/shared/config.py I7). It clears the demo tenants' data, reloads the seed, calls POST /sim/scenario:reset, and also clears Gate's demo ledger data through a documented route if one exists (orphan intents from old reseeds must disappear); if Gate has no such route, add it contract-first, demo-only, and explain. Decision 5A: the seed after reset must leave the inbox empty of the BRD scenario invoices (they are sent from the dock); keep accounts, vendors, contracts, POs, receipts, prior payables, mandate. If the seed today cannot express that, propose the smallest change and record it in docs/04-data and a decision row.
2. apps/web/src/demo/DemoDock.tsx stops using apps/web/src/sandbox: list GET /sim/scenario/catalog (titles in Vietnamese from sim-world data; never show template ids or reason codes), send one with POST /sim/scenario/invoices:send and show its live progress (link to the invoice when it lands), "Sang ngày tiếp theo" with POST /sim/scenario/clock:advance (to next business day 07:00 Vietnam time; the UI shows the business clock), "Khôi phục dữ liệu demo" with POST /m/demo:reset behind a clear confirm, then refresh every cached query. The dock exists only when the web build has demo mode on. The cross-alert button stays visible but disabled with the text "Làm trong console MoMo" (console task comes later) — do not fake it.
3. Write the presenter's script in docs/04-data/sandbox-demo.md: the order to send the scenarios and what each should show (expected colour from sim-world demo_scenarios.json), so a person can run the demo.

## UI checklist (every item was a real verifier blocker in earlier batches; check each screen you touch and state pass/fail)
- Every number, status and sentence comes from the backend. A failed or loading read never shows 0, "none" or an empty list; loading, error (with working retry) and empty are distinct.
- Read errors say the data could not be loaded; write errors with unknown outcome say so and recover with the same Idempotency-Key; 4xx show the server's Vietnamese reason; no raw codes, ids or English internals.
- Controls appear only for roles the docs allow (owner, accountant, store_manager); try all three.
- No double submit; a hung request does not lock the screen; unsent input survives errors and session expiry for the same user only.
- Works under React StrictMode, after reload and when switching panes quickly; late responses never land on another item.
- 900–1920 px with the right pane open: no horizontal page scroll, money and badges never break, only intended containers scroll (never scrollIntoView).
- Money via the existing vnd formatter; dates in Vietnam time.
- Strictly no tags, codes, ids or enum words on screen (reason codes, ULIDs, tool or bot ids, statuses, error codes, XML-like tags), also inside model answers, tables, tooltips, exports and errors: use Vietnamese labels. Every claim shows readable evidence (which document, which source, when). Flow: the next useful action is one obvious click away.
## Change guards (owner, 30/11: "sửa chỗ này hỏng chỗ kia")
- Do not remove, rename or hide any existing visible element, label, button, route or screen unless this task says so. List every removal in the report with the reason.
- Before changing a shared function or component (display-text filter, formatters, App, RightPane, Sidebar, api clients), grep every caller, list them in the report, and add a test proving an unaffected caller still behaves the same.
- Never delete or loosen an existing assertion to make a test pass. Every removed or weakened assertion (unit, db, e2e) goes in the report with the reason; the reviewer reads each one.
- Report a "touched but not intended to change" list: screens and modules you edited outside the task, and how you checked them.
- Changing a shared file in contracts/schemas (used by internal-api and agent-runtime) changes what agents receive and breaks replay cassettes: run `uv run --all-packages pytest -q services/agent-runtime/tests/test_replay_brd14.py` and keep the internal payload unchanged unless the task says otherwise.
- Do not delete apps/web/src/sandbox in this task (T12b does it).

## Gates (report with output tail)
Failing-then-passing test per item; make contracts; pytest tests/contract, non-db core, sim-world and gate tests, services/agent-runtime/tests/test_replay_brd14.py; cd apps/web && npx tsc -b --noEmit && npx vitest run --maxWorkers=6 && npm run lint (no new warnings); update affected e2e specs (cannot run them; never call the real reset from e2e); git diff --check. No new dependencies, no docker, no network, untracked drafts untouched. Report under 400 words: item -> file:line -> test; decisions to confirm.
