# Task T11b — original document and manual entry on the real backend (wiring step 11, part 2)

Repo root of PayMatch, branch feat/web-merchant-ui. Read AGENTS.md (docs are the spec, contract first; never hand-edit packages/contracts-py).

## Skills
`tdd` and `codebase-design`; seams agreed, do not ask: merchant-api HTTP with fake DB/ports plus db-marked tests the reviewer runs; web: rendered components with fake fetch. Self-review, no sub-agents, do not commit.

## Task (backend and web together)
1. GET /m/invoices/{invoice_id}/document (merchant-api.md: exact stored bytes, Digest header, roles O A, tenant checks).
2. PATCH /m/invoices/{invoice_id}/manual-fields (If-Match; only invoices with NON_XML_SOURCE; records who entered; new investigation job; old approval superseded). Owner decision 3A: a small, clear form for PDF/image invoices next to the document, with validation, ETag conflict recovery and visible progress of the new investigation.
3. Web document view (apps/web/src/components/DocumentView.tsx) shows the real file (XML rendered readably, PDF, image) with evidence highlighting only where the backend provides it; handle untrusted content safely (no HTML injection, sandboxed viewer). Move it off apps/web/src/sandbox. The upload flow ends on this screen when manual entry is needed.
4. The "Tải lên X" note in chat is currently local and not saved: leave it, it is a later task (do not delete it).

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

## Gates (report with output tail)
Failing-then-passing test per item; make contracts clean; pytest tests/contract and non-db core tests; cd apps/web && npx tsc -b --noEmit && npx vitest run --maxWorkers=6 && npm run lint (no new warnings); update affected e2e specs (you cannot run them); git diff --check. No new dependencies, no docker, no network, leave untracked drafts alone. Report under 400 words: item -> file:line -> test; checklist results; decisions to confirm.

## Notes
- Record owner decision 3A (manual fields route plus a small form) and any new choice as a row in the decision table of docs/02-architecture/architecture.md.
- You have no Docker: when you change behaviour covered by db-marked tests, update those tests too and list them; the reviewer runs them.
