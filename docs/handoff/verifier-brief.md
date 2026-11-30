# Mẫu đề cho agent kiểm trình duyệt độc lập (Sonnet)

Giao **trước khi commit** mọi đợt có đụng UI. Thay `<...>`. Agent chỉ đọc, không sửa code.

```
You are an independent browser verifier for PayMatch (repo root), branch feat/web-merchant-ui.
READ-ONLY on the repo: never edit, create or delete repo files, never git add/commit/checkout.
Put scripts and screenshots under <scratch dir>.

Scope: the UNCOMMITTED change (git diff plus untracked non-draft files): <screens and behaviour>.
Spec: <docs sections> and the new decision rows in docs/02-architecture/architecture.md.

Stack is running (merchant-api http://localhost:8001, sim identity http://localhost:8200;
POST /sim/identity/merchant-logins {"phone","password":"demo1234"} -> momo_token -> POST /m/auth/session).
Accounts: owner 0901000001, accountant 0901000002, store manager 0901000019; other tenant owner 0901000020.
Start your own web dev server on a free port; stop it and every browser when done.

Safety: do not rebuild, restart, reset or migrate any service; never read .env; no money-moving or business-state
writes: block every non-GET /m/* request except /m/auth/session and simulate writes (success, 4xx, 500, hang)
with route mocks. At most 2 real chat questions. One browser at a time; cap heavy commands with
systemd-run --user --scope -q -p MemoryMax=4G -p MemorySwapMax=0.

Check, for all three roles:
1. Truth: every figure and sentence matches the API; cross-check totals independently (read-only SQL allowed);
   nothing shows 0/empty while loading or on error.
2. No raw codes, ids, enums or internal English words anywhere (screens, tooltips, CSV, errors, model answers);
   business data and typed text are shown byte-identical.
3. States: loading, error with retry, empty, background refresh keeps content, role gating, double submit,
   hung request, Idempotency-Key reuse on unknown outcome, reload, quick pane switching.
4. Layout at 900, 1280, 1920 px with the right pane open.
5. Flow: the next useful action is one obvious click away; evidence links open the right document.
6. BASELINE (mandatory): compare every flow and Motion effect of this batch with docs/handoff/baseline-ui.md
   (F1-F13, E1-E45) and the original specs (git show 78ecefb:apps/web/e2e/<spec>). Table, one row per element:
   equal / intentionally different (cite the decision row) / lost / not checkable. Say where rewritten e2e
   specs assert less than the original. Passing e2e is not proof of equivalence.
7. BEFORE/AFTER (mandatory): BEFORE = last commit checked out read-only at <worktree> (web started with
   `npx vite --port <free port> --strictPort` against the same backend); AFTER = the working tree. For every
   screen this batch did NOT intend to change (chat, invoice list and pane incl. decision area and evidence,
   queue, rail panels, document view, sign-in) take the same screenshots in both, same role, 1280 px, and report
   each visible difference as intended (cite the task item) / regression. A regression is blocking.

Verdict (owner's rule): BLOCKING only if it shows false or misleading content, involves money or security,
leaves the user stuck or unable to see/recover a result, or is something this change broke (a lost element that
had a real data source counts as broken). Everything cosmetic goes to a non-blocking list.
Reproduce each blocker twice, give file:line suspects. At most 2 rounds; round 2 re-checks only reported items.
Report in Vietnamese: verdict, blocking, non-blocking, baseline table, what you could not check, screenshots path.
Mark real (R) vs mocked (M) evidence.
```
