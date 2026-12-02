# Mô hình dữ liệu

Trạng thái: **Đã chốt mức thiết kế (26/11/2026)**. Cột chi tiết chốt khi viết migration.

## 1. Nguyên tắc

- **Core chỉ lưu những gì PayMatch sở hữu.** Dữ liệu của hệ thống bên ngoài (thuế, SIMO, email, Zalo, doanh thu MoMo) đọc qua tool, không sao chép thành bảng nghiệp vụ.
- **Mọi lần gọi tool được lưu làm bằng chứng** (`tool_calls`): input, output, provenance, thời điểm. Tra lại sau 3 tháng vẫn thấy đúng thứ bot đã thấy.
- **File gốc bất biến**: hóa đơn gốc lưu kèm hash; bản ghi chuẩn hóa trỏ về file gốc.
- **Mỗi schema có đúng một service được ghi.** Mọi bảng nghiệp vụ có `tenant_id`; RLS bắt buộc với role `merchant`.
- **Không xóa cứng** dữ liệu nghiệp vụ: dùng trạng thái (`archived`, `disabled`) hoặc bản ghi bù. Nhập tay T11b2 giữ toàn bộ bản chụp hóa đơn và dòng cũ trong `audit_events` chỉ ghi thêm trước khi thay tập dòng hiện hành; dữ liệu trước đó luôn truy lại được.
- **Có version** cho thứ được tham chiếu về sau: mandate, bot, skill, policy.

## 2. Schema

### `core` (ghi: core)

| Nhóm | Bảng | Ghi chú |
|---|---|---|
| Tổ chức | `tenants`, `stores`, `users` | `stores` = chi nhánh/quán; `users.role`: `owner \| accountant \| store_manager` (chỉ `owner` duyệt, D4); `tenants` có chỉ mục duy nhất theo `lower(mailbox)` và `wallet_id` (migration `018_unique_tenant_sources.sql`) để mỗi nguồn đầu vào ngoài chỉ thuộc một tenant |
| Nhà cung cấp | `vendors`, `vendor_accounts`, `vendor_verifications` | `vendor_accounts.status`: `verified \| escrow_only \| retired` (D7); TK + SĐT lưu sẵn; mọi thay đổi TK qua `vendor_verifications` (ai đề xuất, ai duyệt, đã gọi lại số nào) |
| Hợp đồng | `vendor_contracts`, `contract_items` | sku, đơn vị cơ sở, quy cách, đơn giá/đơn vị; `status: draft \| active \| ended`, chỉ chủ chuỗi kích hoạt |
| Hóa đơn | `invoice_documents`, `invoices`, `invoice_lines`, `invoice_messages` | `invoice_documents`: file gốc + sha256 + định dạng; `invoice_messages`: thân email/ghi chú đi kèm (untrusted); khóa chống trùng `(seller_tax_id, symbol, number)`; `invoices.rejection_reason_code` nullable lưu lý do `:reject` để GET thư áp dụng đúng F39 (hóa đơn rejected cũ null trả 404, không fallback mã điều tra) |
| Chứng từ | `purchase_orders`, `goods_receipts`, `payables`, `expense_records` | phiếu nhập do quản lý quán xác nhận; `expense_records` = khoản chi không hóa đơn (QT-05, chỉ ghi nhận) |
| Điện nước | `utility_accounts`, `utility_readings` | lịch sử theo quán |
| Điều tra | `jobs`, `tool_calls`, `findings`, `bot_answers`, `briefs` | `jobs` có `task_type`, lease, attempt; `findings` ghi `bot_version`, `skill_version`, `prompt_hash` |
| Duyệt | `mandates`, `auto_pay_suspensions`, `approvals`, `approval_previews`, `payment_intent_links` | `mandates` có version, ký bằng xác thực mạnh; `approvals` nhiều dòng theo thời gian, tối đa một dòng `active` cho mỗi hóa đơn (cọc: theo PO, `invoice_id` null); có `status`, `job_id`, `amount_vnd`, `payee_account_id`, `channel`; `intent_hash`, `method: single \| bulk \| mandate`, `bulk_batch_id`, `verification`; `approval_previews` lưu bản xem trước có hạn 5 phút gắn version hóa đơn; `payment_intent_links` gắn thế hệ `payment_intent_id → approval_id`; `auto_pay_suspensions`: NCC tạm loại khỏi tự chi (QT-03) |
| Hội thoại | `conversations`, `conversation_messages`, `reports` | câu trả lời lưu kèm `citations`, `unverified_values`, `proposed_actions`; theo người dùng |
| Memory *(Phase 2 E1)* | `bot_memories`, `bot_memory_revisions`, `memory_proposals` | Migration `025_bot_memories.sql`: RLS theo `tenant_id`, khóa ngoại ghép `(tenant_id, vendor_id)` / `(tenant_id, store_id)`, chỉ mục duy nhất theo `source_proposal_id` (đảm bảo duyệt nguyên tử tạo đúng 1 memory) và chống trùng đề xuất chờ; `bot_memory_revisions` chỉ ghi thêm; `staff` và `gate` không có quyền đọc/ghi. Xem [agent-lifecycle-and-memory.md](../03-agents/agent-lifecycle-and-memory.md) |
| Hạ tầng | `outbox`, `outbox_receipts`, `audit_events` | `audit_events` chỉ ghi thêm; `outbox_receipts(source, event_id)` chống bỏ sót khi commit đảo thứ tự `seq`; các tiến trình kết nối bằng login role không-superuser riêng (`merchant_api`, `internal_api`, `worker`, `migrator`), role `staff` chỉ có `INSERT` trên `outbox` cho đúng loại sự kiện của mình |

### `control` (ghi: core — console-api, hệ thống; merchant-api chỉ ghi bot/skill của tenant mình, RLS)

| Bảng | Ghi chú |
|---|---|
| `tools` | registry, đồng bộ từ code (id, mô tả, schema in/out, provenance, scope) |
| `tool_grants` | một quyền theo cặp tenant và tool, tăng phiên bản khi cấp lại hoặc thu hồi |
| `tool_grant_audit` | nhật ký chỉ ghi thêm cho việc cấp, thu hồi và tắt bot tenant phụ thuộc |
| `bot_definitions`, `bot_versions` | scope `system \| tenant` (lộ trình: `marketplace`); trạng thái vòng đời; `required_for` |
| `skills`, `skill_versions` | nội dung markdown có version |
| `policies` | policy nền tảng + kill switch (phạm vi, người đề xuất, người duyệt) |
| `model_configs` | model chính, dự phòng, giới hạn |
| `staff_users`, `staff_roles` | RBAC console |

### `risk` (ghi: core qua console-api và core-worker)

`indicators` (`account_hash`, `tax_id`, `phone`, `card_id`, `merchant_id`) · `hard_blocks` (Gate đọc) · `alerts` · `cases` · `case_actions` (maker-checker) · `cross_alerts` · `access_log` · bảng read model cho console.

### `ledger` (ghi: chỉ payment-gate)

`payment_intents` (state machine, `intent_hash`; unique `invoice_id` **chỉ trên** `authorized | executing | settled`, và một `ledger_entries` settled cho mỗi hóa đơn; escrow gắn `purchase_order_id`) · `payment_tokens` (dùng một lần) · `ledger_entries` (chỉ ghi thêm) · `escrows` (`UNIQUE (approval_id)` ánh xạ 1-1 vĩnh viễn `approval_id → escrow_id`, và partial unique `purchase_order_id` trên `pending | held`) · `daily_budgets` (khóa dòng theo tenant + ngày) · `rail_transactions` (tham chiếu phía rail) · `outbox` (sự kiện `payment.*`, `escrow.*`; core-worker đọc) · `reconciliations` *(lộ trình)*.

## 3. Không lưu trong Postgres

| Dữ liệu | Ở đâu |
|---|---|
| Trace agent (OpenTelemetry) | OTel collector |
| Dữ liệu thế giới bên ngoài | sim-world (bộ nhớ, nạp từ JSON) |
| Prompt khung an toàn | git (`services/agent-runtime/prompts/`) |
| Skill/manifest bot có sẵn | git (`plugins/bots/`), đồng bộ vào `control` khi khởi động |

## 4. Nhập tay và quyền merchant (T11b2, 30/11/2026)

Migration `014_manual_invoice_lines.sql` cấp duy nhất `DELETE ON core.invoice_lines TO merchant` để thay tập dòng hiện hành (`lines: []` làm rỗng, bỏ qua giữ nguyên). Không cấp DELETE cho bảng khác, không đổi policy: RLS ENABLE/FORCE và `merchant_tenant_isolation` từ 004 vẫn áp dụng; merchant không BYPASSRLS.

Mỗi lần nhập thành công thêm `audit_events.action = invoice.manual_fields_updated`, actor là người nhập, resource là invoice. `data.before` lưu toàn bộ bản ghi hóa đơn và các dòng cũ (kể cả mã dòng, số tiền, metadata người/thời điểm nhập trước); `data.entered` lưu payload nhập đầy đủ và `data.invoice_version` là version mới. Bản gốc không đổi. Bản chụp, thay dòng, cập nhật hóa đơn, supersede approval, tạo job, outbox/SSE và idempotency cùng transaction: lỗi bất kỳ thì rollback hết; replay không thêm audit. Quyền UPDATE/DELETE audit vẫn bị thu hồi bởi 005.

T16: `core.tenants.auto_investigate BOOLEAN NOT NULL DEFAULT TRUE` (migration 019). Living demo seed đặt false; đây là cờ nội bộ theo tenant, không đổi payload Invoice/agent.

T18: migration 020 thêm `core.conversations.analysis_batches JSONB NOT NULL DEFAULT []`: mảng thành viên lô bất biến gồm batch_id, created_at, members[{invoice_id, job_id}]. Thừa hưởng quyền riêng tư/RLS và vòng đời reset của hội thoại; trạng thái, màu, số tiền và bot_states đọc trực tiếp từ invoices/jobs. Không đổi subject/session agent.

Phase 2 A2 (02/12/2026): migration `021_console_trace.sql` thêm read-model metadata vận hành chỉ-allowlist cho truy vết Console: `core.job_attempts` (khóa `(tenant_id, job_id, attempt)`, chụp snapshot `bot_versions`/`bot_skills` theo attempt, đánh dấu `superseded`/`LEASE_LOST` khi lease bị thu hồi bởi lần claim kế tiếp), `core.job_trace_spans` (ghép start/end theo `span_id`, không payload/prompt/PII), `core.job_trace_event_receipts` (chống lặp theo `(tenant_id, job_id, attempt, event_id)`), `core.job_tool_events` (metadata thời gian/thời lượng/từ chối tách riêng khỏi bảng bằng chứng `core.tool_calls`), và `risk.trace_access_log` (nhật ký đọc trace chỉ ghi thêm cho `staff`, tách riêng khỏi `risk.access_log` của bằng chứng CSKH). Đường đọc Console dùng hai hàm `SECURITY DEFINER` hẹp `risk.list_console_jobs` và `risk.get_console_job_trace` (owner `migrator`, `search_path = pg_catalog, core, risk, control, pg_temp`, chỉ cấp `EXECUTE` cho login role `console_api`, tự kiểm `platform_admin`/`risk_lead` trong DB và tính `tenant_ref` bằng HMAC-SHA256). Đường ghi gateway `core.record_gateway_tool_event` chỉ cấp `EXECUTE` cho `internal_api` và xác minh attempt lịch sử trước khi ghi `LEASE_LOST`. Hàm dọn theo lô `core.prune_trace_metadata` chỉ dọn metadata vận hành và audit đọc quá hạn retention (`worker`/`migrator`), không chạm `core.tool_calls`, `core.findings`, `core.audit_events` hay `risk.access_log`. Cập nhật `core.truncate_for_demo_reset()` cho toàn bộ bảng mới.
