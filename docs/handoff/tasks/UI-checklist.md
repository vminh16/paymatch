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
