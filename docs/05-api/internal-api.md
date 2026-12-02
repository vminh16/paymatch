# Internal API (`/internal/*`, cổng 8003)

Trạng thái: **v0.3 (26/11/2026)**: agent điều phối ReAct theo loại việc; đã sửa theo review. File OpenAPI: `contracts/openapi/core-internal.yaml`. Chỉ mạng service. Không dùng header `Idempotency-Key`; khóa nghiệp vụ là `(job_id, attempt, bot_id)`.

Hai loại xác thực cho endpoint nghiệp vụ, **không bao giờ trộn** (riêng probe sống/sẵn sàng `GET /internal/healthz` và `GET /internal/readyz` không yêu cầu xác thực, `security: []`):

| Nhóm | Header | Ai |
|---|---|---|
| Job (claim, session, heartbeat, progress, complete, fail) | `X-Service-Key` của agent-worker + `worker_id`, `attempt` trong body | agent-worker |
| Tool, nộp Finding/BotAnswer | `Authorization: Bearer <capability_token>` | agent-worker, nhân danh **điều phối** hoặc **một** bot trong **một** lần chạy |
| Webhook | `X-Service-Key` của sim-world | sim-world |

**Kiểm lease ở mọi lời gọi của job**: `(job_id, attempt, worker_id)` phải là lease đang giữ; sai → `409 LEASE_LOST` và worker dừng job. Capability token mang `attempt`; token của lần chạy cũ bị từ chối dù còn hạn.

## 1. Vòng đời job

Mọi việc của agent là một **job** có `task_type` (`investigate_invoice` · `question` · `report`, xem [agent-runtime.md §2](../03-agents/agent-runtime.md#2-loại-việc)). Không có plan cố định: core chỉ mở phiên (cấp token, nói bot và tool nào được phép), agent điều phối ReAct tự quyết gọi gì; core kiểm **điều kiện hoàn tất** lúc kết thúc.

```
agent-worker                                    internal-api (core)
  POST /internal/jobs:claim ─────────────────►  job queued (hàng đợi theo task_type), lease 120 s, attempt += 1
  POST /internal/jobs/{id}/session ──────────►  token điều phối + token từng bot được phép, tool, ngân sách,
                                         ◄────  bot bắt buộc (nếu điều tra), ngữ cảnh (hóa đơn / lịch sử hội thoại)
  vòng ReAct của chief-accountant:
    POST /internal/tools/{tool_id}:invoke (token điều phối: tool thống kê, tra cứu trusted)
    ask_<bot> → vòng ReAct của bot:
        POST /internal/tools/{tool_id}:invoke (token bot)
        POST /internal/jobs/{id}/findings  hoặc  /bot-answers (token bot) ─► core kiểm, trả bản đã lọc cho điều phối
  POST /internal/jobs/{id}/progress   (service key)
  POST /internal/jobs/{id}/heartbeat  (mỗi 30 s)
  POST /internal/jobs/{id}:complete ─────────►  core kiểm điều kiện hoàn tất, gộp màu / kiểm trích dẫn, ghi kết quả
```

| Method | Path | Body → Kết quả |
|---|---|---|
| POST | `/internal/jobs:claim` | `{worker_id, task_types?: [..]}` → `200 {job_id, task_type, tenant_id, attempt, lease_expires_at, subject: {invoice_id} \| {conversation_id, message_id} \| {report_id}}` hoặc `204`. `SKIP LOCKED`; `question` ưu tiên trước; giới hạn đồng thời theo tenant. `subject` chỉ gồm các id này (lịch sử hội thoại core giữ trong job, chỉ trả qua `/session`) |
| POST | `/internal/jobs/{job_id}/session` | `{worker_id, attempt}` → `{budget: {seconds, max_steps}, supervisor: {capability_token, token_exp, tools: [ToolDefinition]}, bots: [{bot_id, bot_version, description, manifest, skills, prefetch, capability_token, token_exp}], required_bot_ids: [..], skipped: [{bot_id, reason: KILL_SWITCH \| DISABLED}], context}`. `bots` = bot active của tenant có `task_types` chứa loại việc này (điều tra: thêm lọc trigger theo loại hóa đơn), trừ kill switch. `context`: điều tra → `{invoice_id, invoice_type}` (không có chữ untrusted); hỏi đáp → `{messages: [{role: "user", text_trusted} \| {role: "assistant", message_id, citations: [{tool_call_id, values}]}], user: {role, store_ids}, today, invoice_id?}` (tin `user` là câu hỏi của người dùng; tin `assistant` chỉ mang cấu trúc `{message_id, citations}`, không bao giờ mang chữ tự do của câu trả lời trước để giữ ranh giới tin cậy điều phối; `today` là ngày hiện tại theo đồng hồ của core (`LocalDate`, giờ VN, đồng hồ sim-world khi demo) để hiểu "tuần này", "tháng này"; `invoice_id` = `context.invoice_id` của hội thoại, core kiểm lại lúc mở phiên đúng luật thấy hóa đơn như khi tạo hội thoại, không còn thấy thì bỏ trường; token được gắn invoice_id đã kiểm; khi câu hỏi chưa gắn hóa đơn, tool của bot chạy trên hóa đơn của câu hỏi qua `invoice_id` gửi kèm từng lời gọi tool, core kiểm lại ở mỗi lời gọi (§2)); báo cáo → `{report_id, kind, from, to, user: {role, store_ids}}`. Gọi lại trong cùng attempt → cùng nội dung, token mới |
| POST | `/internal/jobs/{job_id}/heartbeat` | `{worker_id, attempt}` → `{lease_expires_at, tokens: [{holder: supervisor \| <bot_id>, capability_token, token_exp}]}` |
| POST | `/internal/jobs/{job_id}/progress` | `{worker_id, attempt, events: [{type: supervisor.step \| bot.started \| bot.tool_called \| bot.finished \| bot.failed \| answer.delta, step?, bot_id?, tool_id?, severity?, reason_code?, text_delta?, at}]}` → `204`. `text_delta` chỉ được phép (và bắt buộc dạng chuỗi) khi `type = answer.delta` (chỉ dùng cho hỏi đáp, luồng chữ của câu trả lời hiển thị như untrusted); mọi `type` khác không được mang `text_delta`. `bots_called.bot_version` lấy từ snapshot của attempt thay vì gán cứng `1` |
| POST | `/internal/jobs/{job_id}/trace-events` | `{worker_id, attempt, events: [JobTraceEventItem]}` (`1..100` phần tử) → `204`. Xác thực `X-Service-Key` của `agent-worker`, kiểm lease nguyên tử `(job_id, attempt, worker_id)`, idempotent theo `(job_id, attempt, event_id)`, ghép bắt đầu/kết thúc theo `span_id`, chỉ nhận metadata nằm trong allowlist (không payload, không prompt text, không stack trace, không PII), không phát lên SSE merchant. Tool ngoài registry được chuẩn hóa về `__unknown_tool__` |
| POST | `/internal/jobs/{job_id}/findings` | token bot (chỉ `investigate_invoice`); body `FindingSubmission` → `201 FindingForSupervisor {finding_id, bot_id, severity, reason_codes, evidence}` (đã áp mức sàn, **đã bỏ `reason`**). Kiểm: `bot_id` = `sub` của token; mọi `evidence[].tool_call_id` thuộc cùng job, attempt, bot; `ref_id` đúng mẫu và có trong output tool_call; đã gọi đủ `prefetch` (miễn cho Finding lỗi fail-closed: `reason_codes` chỉ gồm `BOT_TIMEOUT`/`BOT_INVALID_OUTPUT`, `evidence` rỗng; core luôn áp sàn vàng cho Finding này, để bot hết giờ trước khi kịp prefetch vẫn ghi nhận được thay vì làm job `:fail`); `reason` ≤ 1000 ký tự. Một bot được gọi nhiều lần trong job → Finding sau thay Finding trước (giữ lịch sử). Job đã xong → `409 INVALID_STATE` |
| POST | `/internal/jobs/{job_id}/bot-answers` | token bot (`question`, `report`); body `{bot_id, facts: [{key: FactKey, value: string \| integer \| number, tool_call_id}], reason_codes: [ReasonCode]}` (số tiền là số nguyên, giữ nguyên kiểu số nguyên khi trả lại) → `201 BotAnswer`. `facts[].key` bắt buộc thuộc danh mục `FactKey` do registry sở hữu (`schemas.md §3`); với `value` kiểu **số**, core kiểm xuất hiện trong output của `tool_call_id` cùng `(job_id, attempt, bot_id)`; với `value` kiểu **chuỗi**, core chỉ chấp nhận khi trường nguồn trong output của `tool_call_id` có `provenance = trusted` (từ chối/gỡ mọi chuỗi đến từ trường hoặc tool `untrusted`) |
| POST | `/internal/jobs/{job_id}:complete` | `{worker_id, attempt, result}` → `200 {status, …}`. `result` theo loại việc: **điều tra** `{brief: {lines ≤ 5 × 200 ký tự, cited_evidence, model, prompt_hash}}` → core: thêm vàng `BOT_NOT_RUN` cho bot bắt buộc chưa có Finding, `BOT_DISABLED` cho bot bắt buộc trong `skipped`; chạy kiểm tra hệ thống (§4); gộp màu; ghi trạng thái hóa đơn bằng CAS từ `investigating` ([bảng](merchant-api.md#2-hóa-đơn)); trả `{final_severity, invoice_status}`. **Hỏi đáp / báo cáo** `{answer: {text, citations: [{tool_call_id, values: [string]}], tables?: [{columns, rows, tool_call_id}], proposed_actions: [ProposedAction]}}` → core kiểm trích dẫn (con số không có trong tool_call được trích → gỡ, gắn cờ `unverified`; mọi cụm có chữ số trong `text` phải khớp một giá trị trích dẫn đã kiểm, chi tiết ở [merchant-api.md §3a](merchant-api.md#3a-hỏi-đáp-với-trợ-lý-v1)), kiểm `proposed_actions` là loại hợp lệ và thuộc tenant/quán của người hỏi; lưu thành tin nhắn trả lời và phát `message.completed` cùng transaction |
| POST | `/internal/jobs/{job_id}:fail` | `{worker_id, attempt, error_code, detail}` → `200 {will_retry}`. Tối đa 2 attempt; hết lượt: điều tra → hoàn tất như `:complete` không có brief (bot bắt buộc thiếu thành vàng); hỏi đáp → tin nhắn trả lời `failed` "Chưa trả lời được.", phát `message.completed` (`status = failed`) và SSE `job.completed` |
| GET | `/internal/model-configs` | → `[ModelConfig]` |

Token **điều phối** (`sub = "supervisor"`) bắt buộc `bot_version = null` và không bao giờ có tool trả chữ `untrusted` (`inbox`, `chat_messages`, `invoices`); core từ chối cấp nếu cấu hình sai. Token **bot** (`sub = "<bot_id>"`) bắt buộc `bot_version >= 1` và chỉ có tool trong manifest của bot ∩ tool cho phép của loại việc. Thời hạn tối đa của mọi capability token là **120 s** (`exp - iat <= 120`, gia hạn qua `/heartbeat`).

Agent-worker bật gửi metadata runtime bằng `TRACE_EVENTS_ENABLED=true`. Mỗi lần gửi có thời hạn `TRACE_EVENTS_TIMEOUT_S` (mặc định 1 giây). Sau lỗi gửi phụ trợ đầu tiên, worker bỏ các lần gửi còn lại của attempt để giữ ngân sách xử lý nghiệp vụ. Core vẫn ghi metadata do chính core quan sát.

Bật `PROFESSIONAL_PROMPT_ENABLED=true` trên internal-api để phát hành gói prompt Phase 2. Lần mở session đầu chốt gói `professional_prompt`, cấu hình model đang áp dụng (`selected_model_config`), các vai và nội dung skill đã duyệt theo attempt. `BotSessionGrant.role_md` và `prompt_skills` có mặt khi bot dùng vai mới. `skills` tiếp tục mang skill legacy và thông tin prefetch. Lượt dùng prompt mới ghi `skills_used` theo đúng thứ tự đã nạp, với hash nội dung UTF-8 của phần thân skill. Field này là metadata trên Finding và trace. Heartbeat chỉ làm mới token cho quyền còn hiệu lực.

Khi merchant-api bật `QUESTION_CONTEXT_ENABLED`, session hỏi đáp trả thêm `resolution` và lịch sử assistant có thể có `turn_refs`. Core lấy tham chiếu hóa đơn hoặc đơn nhập hàng theo thứ tự nguồn có trích dẫn đã kiểm của attempt hoàn tất. Nếu Core xác định đúng một đối tượng hoặc câu hỏi chọn đối tượng đầu tiên trong danh sách, `invoice_id` hoặc `purchase_order_id` mang đối tượng đã kiểm. `needs_clarification` yêu cầu hỏi lại bằng mẫu có sẵn. Core đọc quyền hiện tại và kiểm lại phạm vi trước khi phát kết quả đọc.

Session ghim phiên bản quyền tool theo attempt và ký `tool_grant_versions` vào token. Khi liệt kê hoặc gọi tool, Core yêu cầu quyền vẫn cùng phiên bản và đang hiệu lực, trả `403 TOOL_NOT_GRANTED` khi không còn quyền. Core đối chiếu lại dưới khóa khi lưu kết quả gọi. Heartbeat cấp lại token trong phạm vi đã ghim và runtime dùng toàn bộ danh sách token mới. Quyền cấp ở phiên bản mới chỉ có hiệu lực trên attempt mới.

`MEMORY_AGENT_ENABLED` mở `memory_proposals_enabled` cho lượt điều tra và cho phép cấp `bot_memory` cho bot chuyên môn hỏi đáp có chứng từ đã phân giải, theo quyền tool tenant. `FindingSubmission.memory_proposals` gắn mỗi đề xuất với tool_call đã kiểm trong Finding, còn đối tượng do Core lấy từ hóa đơn. Chỉ lượt hoàn tất tạo đề xuất chờ duyệt. `bot_memory` nhận `{}`, trả ghi nhớ đã duyệt còn hạn với `provenance=untrusted` và chỉ đọc theo bot, tenant, chứng từ và vai người hỏi.

## 2. Tool

| Method | Path | Body → Kết quả |
|---|---|---|
| GET | `/internal/tools` | capability token (điều phối hoặc bot) → `[ToolDefinition]` của tool trong token |
| POST | `/internal/tools/{tool_id}:invoke` | capability token (điều phối hoặc bot); `{input, invoice_id?}` → `200 ToolResult`. `invoice_id` (job `question`/`report`, token `invoice_id = null`): hóa đơn câu hỏi nhắc tới (`context.invoice_id` hoặc `invoice_id` trong câu hỏi có cấu trúc của điều phối, runtime gắn bằng code, không lấy từ tham số tool của model); core kiểm hóa đơn thuộc tenant và, với store_manager, thuộc `store_ids` của token (đúng luật khi tạo hội thoại) rồi mới chạy tool trên hóa đơn đó. Không thấy, hoặc khác hóa đơn đã gắn trong token điều tra → `ToolResult.error` `NOT_FOUND`. Kiểm lại kill switch (tenant, bot, tool) ở **mỗi** lần gọi → `423 KILL_SWITCH_ACTIVE`. Input sai schema → `400`. Nguồn dữ liệu lỗi → `200` với `ToolResult.error` (bot ghi vàng) |

Tool chỉ-đọc, chỉ dữ liệu của `tenant_id` trong token, và với dữ liệu gắn hóa đơn thì chỉ của `invoice_id` trong token (hoặc `invoice_id` đã kiểm của lời gọi) hoặc NCC của nó. Mọi lần gọi ghi `tool_calls` (input, output, provenance, attempt).

**Tool cần hóa đơn mà không có hóa đơn → lỗi, không bao giờ trả kết quả rỗng/âm tính.** `price_check`, `three_way_match`, `vendor_registry`, `cross_alerts`, `official_fraud_list`, `einvoice_portal`, `utility_baseline`, `payment_policy_preview` trả `ToolResult.error` `INVALID_INPUT` khi không có hóa đơn; `invoices` khi không có hóa đơn, `invoice_ids` lẫn `purchase_order_id`; `vendor_contracts` khi không có cả hóa đơn lẫn `vendor_id`; `payables_ledger` khi không có hóa đơn, `vendor_id` lẫn `purchase_order_id`; `purchase_orders`, `goods_receipts` khi không có hóa đơn, `vendor_id` lẫn `purchase_order_id`; `tax_id_lookup`, `tax_risk_list` khi không có hóa đơn lẫn `tax_id`. Các tool còn lại không gắn hóa đơn (`price_history`, `inbox`, `chat_messages`, `utility_bills`, `momo_revenue`, `account_balance`, `spending_limits` và tool thống kê).

**Danh mục tool v1 và nguồn** (bổ sung được khi phát triển, xem [tools.md](../03-agents/tools.md)):

| Tool | Input | Nguồn | Provenance |
|---|---|---|---|
| `invoices` | `{}` (hóa đơn của job), `{invoice_ids}` cùng NCC hoặc `{purchase_order_id}` (hỏi đơn) | DB `core` | số trusted, `untrusted.*` untrusted |
| `vendor_contracts` | `{vendor_id?}` | DB `core`, chỉ hợp đồng `active` | trusted |
| `price_check` | `{mappings: [{line_id, sku}]}` | DB `core`. **Quy cách lấy từ `ContractItem.pack_qty`**, số trong hóa đơn do code parse từ `DVTinh`/tên hàng; LLM chỉ chọn `sku`. Trả `{line_id, sku, unit_price_invoice, unit_price_contract, delta_pct, pack_qty_contract, pack_qty_parsed \| null}` | trusted |
| `price_history` | `{sku, months ≤ 12}` | DB `core` | trusted |
| `purchase_orders`, `goods_receipts`, `payables_ledger` | `{vendor_id?, purchase_order_id?}` | DB `core` | trusted |
| `three_way_match` | `{}` | DB `core` (code đối chiếu) | trusted |
| `inbox` | `{since?}` (thư từ địa chỉ của NCC) | `GET /sim/inbox/messages` | **untrusted** |
| `chat_messages` | `{since?}` | `GET /sim/chat/threads`, `…/messages` | **untrusted** |
| `vendor_registry` | `{}` (NCC của hóa đơn) | DB `core`: TK `verified`/`escrow_only`, SĐT lưu sẵn (che), **các lần xác minh đã duyệt** (để không báo lại yêu cầu đổi TK đã xử lý ở F12) | trusted |
| `cross_alerts` | `{}` | DB `risk` (indicator của hóa đơn) | trusted |
| `official_fraud_list` | `{}` | `GET /sim/simo/indicators:check` cho TK, SĐT, MST của hóa đơn | trusted |
| `einvoice_portal` | `{}` | `GET /sim/einvoice/invoices` (trả `found`, `invoice_status_code` `1..6` [`tthai`], `processing_status_code` `0..8` [`ttxly`], `illegal_flag` [`bhphap`], `tax_authority_code`, `total_vnd`, `related_invoice`) | trusted |
| `tax_id_lookup` | `{tax_id}` | `GET /sim/tax/taxpayers/{tax_id}` (trả `status_code` ∈ `{"00","01","02","03","04","05","06","07","09","10"}` theo `TT 90/2026`, không có `"08"`; kèm `status_label`, `status_reason_code`) | trusted |
| `tax_risk_list` | `{tax_id}` | `GET /sim/tax/risk-list/{tax_id}` (trả `listed`, `list_name`, `listed_on`) | trusted |
| `utility_bills`, `utility_baseline` | `{store_id?, months ≤ 12}` | DB `core` (code tính trung vị, khoảng bình thường) | trusted |
| `momo_revenue` | `{store_id, month}` | `GET /sim/revenue` | trusted |
| `account_balance` | `{}` | `GET /sim/rails/wallets/{wallet_id}` | trusted |
| `spending_limits` | `{}` | mandate + `PlatformLimits` + `GET /gate/budgets/{tenant_id}/{date}`; `daily_budget.auto_pay_remaining_vnd` = max(0, `auto_pay_limit_vnd` − `auto_pay_used_vnd` − `auto_pay_reserved_vnd`) do code tính | trusted |
| `payment_policy_preview` | `{}` | `POST /gate/evaluate` (không tác dụng phụ) | trusted |

**Tool thống kê, tra cứu cho hỏi đáp** (điều phối và bot dùng được; truy vấn viết sẵn, chỉ tham số; lọc theo `store_ids` của người hỏi):

| Tool | Input | Trả về |
|---|---|---|
| `invoice_search` | `{status?, severity?, vendor_id?, store_id?, reason_code?, issued_from?, issued_to?, due_from?, due_to?, unpaid_only?, limit ≤ 50}` | một trang hóa đơn (chỉ phần số + id, tên NCC từ registry, có `due_on`) và `total_count`, `total_vnd`, `by_status: [{status, count, total_vnd}]` tính trên **toàn bộ** hóa đơn khớp lọc. Hạn trả lọc theo ngày (giờ VN), gồm cả hai đầu. `unpaid_only` = còn phải trả: `new`, `investigating`, `auto_pay_eligible`, `pending_approval`, `blocked`, `approved`, `scheduled`, `payment_failed` ("tuần này phải trả gì") |
| `invoice_explain` | `{invoice_id}` | màu, mã lý do và reason_labels từ catalogue cạnh đúng Finding (không có `reason`), trạng thái, lịch chi |
| `spending_summary` | `{from, to, group_by: vendor \| store \| invoice_type \| month, store_id?, vendor_id?}` | tiền thực trả theo ngày thanh toán giờ VN, tổng và hai tổng nguồn, số hóa đơn đã trả theo nhóm, nhãn tiếng Việt và scope_note; dùng chung nguồn payment_history (tools.md §6) |
| `vendor_stats` | `{vendor_id, months ≤ 12}` | số hóa đơn, tổng giá trị hóa đơn (không phải tiền đã chi), số lần vượt giá hợp đồng, số lần vàng/đỏ |
| `price_trend` | `{sku?, vendor_id?, months ≤ 12}` | mỗi cặp (NCC, SKU), có `item_name` từ hợp đồng để hiển thị thay mã, có hợp đồng đang hiệu lực một chuỗi: đơn giá quy về đơn vị cơ sở của hợp đồng (cùng NCC; quy cách như `price_check`, dòng không đọc được quy cách bị bỏ và đếm `unparsed_line_count`), trung bình/min/max theo tháng phát hành, chênh lệch so hợp đồng, tháng mới nhất so tháng có dữ liệu liền trước (`went_up`), tháng mới nhất so hợp đồng (`above_contract`). Không có dòng nào → `has_history = false`, không suy ra xu hướng. Bỏ `sku` → chỉ trả chuỗi `went_up` hoặc `above_contract` ("mặt hàng nào tăng giá"), kèm `series_count`, `with_history_count`. Bỏ hóa đơn trùng (`duplicate_of`) |
| `queue_status` | `{}` | số hóa đơn theo trạng thái; chờ duyệt (`pending_approval_count`, `pending_approval_total_vnd`, chỉ `pending_approval`) và bị chặn (`blocked_count`, `blocked_total_vnd`) là hai số riêng; `nearest_due_on` = hạn trả sớm nhất của hóa đơn `pending_approval` |
| `utility_summary` | `{store_id?, months ≤ 12}` | điện nước theo quán, so khoảng bình thường |
| `payment_history` | `{from, to, vendor_id?}` | hai nguồn có nhãn, ký hiệu/số hóa đơn; payment_id/payment_intent_id/channel nullable cho công nợ cũ; tổng, số hóa đơn và tổng từng nguồn, scope_note (tools.md §6) |
| `daily_digest` | `{date?, due_days?}` | tổng hợp ngày nghiệp vụ do code tính (mặc định hôm nay theo đồng hồ backend, `due_days` 1..30 mặc định 7): hóa đơn mới theo nguồn, màu/số tiền, tự chi hôm nay từ Gate, bị chặn kèm nhãn lý do tiếng Việt, chờ duyệt kèm hướng dẫn P1 và danh sách đủ điều kiện duyệt lô do code chọn (P2), đến hạn N ngày so số dư ví (P4, ẩn số dư với quản lý quán), kèm `summary_lines` và `suggested_actions` |

Mọi số trong các tool này do code tính; tool trả `ToolResult` trusted.

## 3. Mức sàn từ output tool

Khi nhận Finding, core xem các tool_call **trusted** của bot đó trong attempt này và tự thêm mã lý do, bất kể bot viết gì:

| Output tool | Mã thêm |
|---|---|
| `price_check.delta_pct > 0` ở dòng nào đó | `PRICE_ABOVE_CONTRACT` |
| `pack_qty_parsed` khác `pack_qty_contract`, hoặc không parse được | `PACK_SIZE_CHANGED` |
| `three_way_match` báo vượt số lượng / thiếu phiếu nhập | `QUANTITY_ABOVE_NORM` / `NO_GOODS_RECEIPT` |
| `utility_baseline` ngoài khoảng bình thường | `UTILITY_OUT_OF_RANGE` |
| `tax_id_lookup.status_code` ∈ `{"01","03","05","06","07"}` | `MST_INACTIVE` |
| `tax_risk_list.listed == true` hoặc `einvoice_portal.illegal_flag == true` | `TAX_RISK_LIST` |
| `einvoice_portal.found == false`, hoặc `processing_status_code` ∈ `{2, 4}`, hoặc `invoice_status_code` ∈ `{4, 6}` | `INVOICE_NOT_FOUND_ON_PORTAL` |

Ánh xạ đầy đủ 10 mã MST và mã cổng HĐĐT (`tthai` 1–6, `ttxly` 0–8) sang `ReasonCode` hiện có (và mục *"Đề xuất chưa áp dụng"*) xem [tools.md §4a](../03-agents/tools.md#4a-quy-ước-tra-cứu-thuế-tax_id_lookup-einvoice_portal-tax_risk_list).

Bot không gọi tool nào mà báo `OK` thì vẫn bị chặn bởi luật `prefetch` (§1) và kiểm tra hệ thống (§4).

## 4. Kiểm tra hệ thống lúc `:complete` (điều tra hóa đơn)

Core tự kiểm bằng **dữ liệu đã có trong DB**, không gọi ra ngoài, nên agent-runtime bị chiếm cũng không làm hóa đơn xanh được và không thêm độ trễ:

| Kiểm tra | Mã nếu trúng |
|---|---|
| indicator của hóa đơn khớp `risk.cross_alerts` đang `published` (bắt cả cảnh báo chéo phát hành trong lúc job chạy) | `CROSS_ALERT_HIT` (vàng, bắt buộc xác minh) |
| indicator khớp `risk.hard_blocks` | `OFFICIAL_FRAUD_LIST` (đỏ) |
| Bất kỳ TK người bán nào trích từ hóa đơn (`NBan/STKNHang`, `TTKhac` chứa STK người bán, hoặc `DLQRCode`) mà không trùng TK `verified` nào của NCC, và không có xác minh F12 đã duyệt cho TK đó | `PAYEE_CHANGE_REQUEST` (đỏ) |

Tra SIMO và danh sách rủi ro thuế vẫn do bot `fraud-control` và `tax` làm qua tool (dữ liệu giả lập của sim-world).

## 5. Webhook từ sim-world

| Method | Path | Body → Kết quả |
|---|---|---|
| POST | `/internal/webhooks/rails` | Payload phân biệt theo `type` (`oneOf` theo hằng `type`): `card.authorization_declined` mang `data: {card_id, merchant_id, reason: wrong_merchant \| already_used \| over_amount}` → core phát `indicator.flagged` (F8); `transfer.settled` / `transfer.failed` mang `data: {rail_txn_id, idempotency_key, status, failure_code}` (không có trường thẻ) → chỉ để đối soát, trạng thái chi do Gate quyết. Trả `204`, idempotent theo `event_id` |

Hộp thư và hóa đơn điện nước **không dùng webhook**: core-worker hỏi định kỳ (2 s ở demo), như đọc IMAP thật.

**Phạm vi quán khi hỏi về hóa đơn:** token có hóa đơn đã kiểm vẫn phải giữ `store_ids` trên các truy vấn cùng NCC (`invoices`, `price_history`, PO, phiếu nhập, sổ công nợ). Sổ công nợ cũ không có quán không được trả cho quản lý quán. Hộp thư/tin nhắn không có quán riêng: quản lý quán phải chọn hóa đơn thấy được, không được đọc toàn bộ hộp thư tenant khi chưa có hóa đơn.

T10d5: `price_trend` trả `comparable_count` trên toàn bộ cặp trước khi lọc `series`
và `comparison_note`. Không có cặp nào có hai tháng → “Chưa đủ lịch sử để so sánh”;
câu trả lời thống kê không được kết luận không tăng. Vẫn liệt kê mặt hàng vượt hợp đồng.

T10d5 — khoảng thống kê là bằng chứng: `invoice_search` trả cả `issued_from`,
`issued_to`, `due_from`, `due_to` (null nếu không lọc); `payment_history` trả `from`,
`to` như `spending_summary`; `vendor_stats` trả `from`, `to` đúng cửa sổ truy vấn
(bao gồm hai đầu, ngày phát hành null vẫn giữ). `price_trend` trả `from`, `to` bên
cạnh `from_month`, `to_month`. `utility_summary.stores` trả `from_month`, `to_month`
cho chính các kỳ đã lấy mỗi quán/loại điện nước (tối đa `months` kỳ, không ngầm cửa
sổ lịch). `queue_status` không lọc kỳ.

Nguồn tool giữ ISO; câu trả lời và bảng hiển thị ngày `dd/mm/yyyy`, tháng `mm/yyyy`.
Bộ xác minh đối chiếu ngày/tháng hợp lệ sau chuẩn hóa với giá trị ISO nguồn;
ngày bịa hoặc không tồn tại vẫn bị thay bằng `[?]`. Định dạng do code đảm bảo trước
khi stream và lưu hiển thị, không phụ thuộc model làm đúng hướng dẫn.

T10d6: Khoảng ngày/tháng với dấu gạch ngang được chuẩn hóa thành hai đầu “đến” trước khi kiểm, kể cả trong trích dẫn. Trích dẫn sai bị bỏ; `unverified_values` chỉ ghi giá trị bị thay bằng `[?]` trong nội dung hiển thị. Khi chưa so được giá theo tháng, code nêu `with_history_count` trên `series_count`, chỉ kết luận vượt hợp đồng cho mặt hàng có dữ liệu.

`utility_summary`: `months` chỉ chọn kỳ hiển thị. Mỗi kỳ so với tối đa 12 kỳ trước nó, không chứa kỳ đang xét; trung vị đúng cả khi số mẫu chẵn, khoảng bình thường 0,60× đến `UTILITY_OUTLIER_RATIO`×. `median_amount_vnd` là baseline kỳ mới nhất; `out_of_range_months` chỉ đếm các kỳ so được, `comparable_months` nêu phạm vi. Không có baseline → trung vị và số kỳ bất thường là null, `comparison_note` nêu chưa đủ lịch sử.

T10d6: `queue_status` trả `pending_approval_summary`, `blocked_summary` — hai câu tiếng Việt do code dựng, đi kèm đúng số lượng và tổng tiền từng trạng thái. Khi không có khoản chờ duyệt nhưng có khoản bị chặn, runtime chỉ sửa mệnh đề gọi khoản bị chặn là chờ duyệt, giữ số dư và phần trả lời khác; nêu không có khoản chờ duyệt để so sánh, kèm hai câu có trích dẫn. Chỉ bỏ bảng nguồn hàng chờ có mệnh đề gọi tiền bị chặn là chờ duyệt; giữ bảng đúng.

`utility_baseline` cũng loại kỳ từ tháng phát hành hóa đơn trở đi (thiếu ngày dùng tháng của đồng hồ core); không dùng kỳ đang xét trong lịch sử, kể cả sau khi poller đã ghi reading.

T10d8 — `utility_summary`: `current_month` = Tháng hiện tại theo giờ Việt Nam.; `stores_with_current_data_count` = Số quán có ít nhất một số đo tháng hiện tại.; `stores_without_current_data_count` = Số quán được phép xem không có số đo tháng hiện tại.; `readings_with_current_data_count` = Số bản ghi điện nước tháng hiện tại.; `readings_without_current_data_count` = Số cặp quán và loại điện nước đã đăng ký thiếu số đo tháng hiện tại.; `compared_readings_count` = Số bản ghi tháng hiện tại có lịch sử trước đó để so sánh.; `not_comparable_readings_count` = Số bản ghi tháng hiện tại chưa đủ lịch sử để so sánh. Không dùng thuật ngữ tiếng Anh trong câu hiển thị.

T10d8 — `invoice_search.summary` là câu tiếng Việt do code dựng. Tìm khoản chưa trả đến hạn thành công và rỗng: không có hóa đơn chưa thanh toán đến hạn trong kỳ; `next_due_invoice` là hóa đơn chưa trả gần nhất sau `due_to` (số hóa đơn, số tiền, hạn trả cũng nằm trong câu), giữ phạm vi quán và bộ lọc khác; null nếu không có hoặc truy vấn không cần tìm kỳ tiếp. Chỉ lỗi mới nói chưa có dữ liệu.

`utility_summary.compared_stores_count` đếm quán có ít nhất một bản ghi tháng hiện tại so được; `not_comparable_stores_count` đếm quán có ít nhất một bản ghi tháng hiện tại chưa đủ lịch sử. Hai tập có thể trùng khi quán có nhiều loại điện nước.

T14: Subject lưu `purchase_order_id` từ hội thoại; subject công khai khi claim vẫn chỉ gồm conversation/message. Session hỏi đáp thêm `purchase_order_id?` sau khi kiểm lại tenant/quán như hóa đơn. Runtime truyền ngữ cảnh đơn vào điều phối và bot chuyên môn, gắn tham số `purchase_order_id` bằng code cho `purchase_orders`, `goods_receipts`, `payables_ledger`, `invoices`. Core kiểm quyền thấy đơn mỗi lần gọi. `invoices` nhận thêm `purchase_order_id?`; `payables_ledger` lọc hóa đơn gắn đúng đơn khi có tham số này (không kéo công nợ cũ không có liên kết). Không đổi envelope invoke, token hoặc payload điều tra.

T14 — Dữ kiện hỏi đơn: chỉ session có đơn còn thấy được cấp thêm ba tool trusted `purchase_orders`, `goods_receipts`, `payables_ledger` cho điều phối (vẫn giao với tool_grants). Điều phối đọc trực tiếp trạng thái/lượng nhận và số, ký hiệu, trạng thái hóa đơn liên kết từ sổ công nợ; chuyên viên giữ tool `invoices` có chữ không tin cậy. Không mở quyền này cho điều tra hoặc câu hỏi không gắn đơn; giữ enum FactKey và schema ask bot để replay không đổi.


T15: Thêm `supervisor.tool_called` vào progress, chỉ mang `tool_id` và `at`, không input/output. AnswerSubmission và payload model giữ nguyên. `answer.delta` vẫn chỉ phát một lần sau kiểm nguồn. Số tháng thuộc kỳ được trích, số mục liệt kê có chứng cứ và chênh lệch/tỷ lệ tính từ hai giá trị được trích chỉ được giữ khi code xác minh quan hệ ngay tại vị trí đó; không dùng chúng làm nguồn cho số tiền khác.

Phase 2 A2 (02/12/2026): `POST /internal/tools/{tool_id}:invoke` nhận thêm hai header tùy chọn `X-Trace-Span-Id` và `X-Trace-Parent-Span-Id` để gắn cây cha–con cho metadata gọi tool (không đổi body/response). Core tool gateway chỉ ghi `core.tool_calls` cho các lần thực thi hợp lệ của executor; các lượt bị từ chối trước executor (`403 TOOL_NOT_GRANTED`, `423 KILL_SWITCH_ACTIVE`, `400 VALIDATION_FAILED`, `409 LEASE_LOST`) chỉ ghi metadata allowlist vào bảng vận hành `core.job_tool_events` qua đường ghi hẹp tách khỏi quyền ghi bằng chứng của worker, và tuyệt đối không tính là bằng chứng cho prefetch/citation. Token `401` không xác minh được không bao giờ gắn vào job nào. Chỉ gateway sau khi xác minh capability token và attempt đã từng được core claim mới được ghi metadata `LEASE_LOST` vào attempt lịch sử.
