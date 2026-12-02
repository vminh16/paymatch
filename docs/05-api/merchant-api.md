# Merchant API (`/m/*`, cổng 8001)

Trạng thái: **v0.2 (26/11/2026)**, đã sửa theo review. File OpenAPI: `contracts/openapi/core-merchant.yaml`.

Mọi endpoint nghiệp vụ cần `Authorization: Bearer <session_jwt>` (trừ `POST /m/auth/session`, cùng hai probe không xác thực `GET /m/healthz`, `GET /m/readyz`). Tenant lấy từ token, **không bao giờ** từ đường dẫn hay body. Cột **Vai**: O = owner, A = accountant, S = store_manager. S chỉ thấy hóa đơn, PO, phiếu nhập, sự kiện có `store_id` thuộc quán được gán; hóa đơn chưa gắn quán (`store_id = null`) S không thấy. **Step-up** = body phải có `auth_proof` hợp lệ cho đúng `action_hash` (cách tính ở [schemas.md §4](schemas.md#4-duyệt-và-chi)).

## 1. Phiên và xác thực mạnh

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| POST | `/m/auth/session` | — | `{momo_token}` → `{session_jwt, expires_at, user: User}`. Core kiểm `momo_token` với JWKS của bên định danh (demo: `GET /sim/identity/.well-known/jwks.json`) |
| GET | `/m/me` | O A S | `User` + `tenant {tenant_id, name, tax_id}` + `permissions[]` |

Luồng step-up (một lần cho mỗi hành động nhạy cảm):
1. Client lấy `action_hash` từ endpoint xem trước tương ứng (approval-preview, batch preview, escrow-preview); **client không tự cài JCS/SHA-256**. Duyệt có xác minh gọi lại: `POST /m/invoices/{id}/approval-preview {verification}`. Các thao tác step-up khác (NCC, hợp đồng, mandate, gỡ tạm ngưng tự chi): `POST /m/step-up-previews {action, resource_id, payload}` (O) → `{action, resource_id, action_hash}`; payload và nguồn của từng thao tác ở schemas.md §4. Core kiểm payload bằng đúng validator của thao tác (sai → `400 VALIDATION_FAILED`), tài nguyên không thấy → `404`, không lưu gì. Lúc ghi, core dựng lại payload và tính lại hash; dữ liệu đổi từ lúc xem trước → `403 STEP_UP_INVALID`, client xin preview mới.
2. Client gọi bên định danh `POST /sim/identity/step-up-challenges {momo_token, action_hash}` rồi `:verify {otp}` → `auth_proof`. Ngoài đời đây là SDK sinh trắc/OTP của MoMo; core không giữ OTP.
3. Client gửi `auth_proof` trong body. Core kiểm chữ ký, `sub` = người dùng, `action_hash` = hash core tự tính lại, `amr` có yếu tố mạnh, `jti` chưa dùng, còn hạn.

## 2. Hóa đơn

**Trạng thái sau khi điều tra** (internal-api ghi lúc `:complete`):

| Màu | `auto_pay` (trong hạn mức, NCC trong danh sách, không bị tạm loại, trong khung giờ) | `auto_pay` (ngoài điều kiện) hoặc `ask_first` | `review_only` |
|---|---|---|---|
| 🟢 | `auto_pay_eligible` → core-worker tạo approval `mandate` → `approved` | `pending_approval` (duyệt hàng loạt được) | `pending_approval` |
| 🟡 | `pending_approval` | `pending_approval` | `pending_approval` |
| 🔴 | `blocked` | `blocked` | `blocked` |

**Hóa đơn tổng ≤ 0** (điều chỉnh giảm `TCHDon 2`, chiết khấu `TCHDon 5`, hóa đơn 0 đ): vẫn điều tra như thường (màu và mã lý do giữ nguyên để lộ hóa đơn giả), nhưng ở `:complete` core đặt `no_payment_due` thay cho 🟢/🟡 ở bảng trên; 🔴 vẫn `blocked`. `no_payment_due` không vào hàng chờ duyệt và `allowed_actions` không có `approve`/`schedule`/`pay_now`/`create_escrow`; Gate DENY `NON_POSITIVE_AMOUNT` là lưới an toàn. v1 **không tự trừ** số điều chỉnh vào hóa đơn khác: UI báo chủ chuỗi tự xử lý ([ux-flows.md](../06-ui/ux-flows.md)); hóa đơn gốc lấy từ `related_invoice`.

`review_only` = PayMatch chỉ đối soát, không phát lệnh chi: `:approve`, `:schedule`, `:pay-now`, duyệt hàng loạt trả `409 INVALID_STATE` (kèm `current_status` và `errors: [{field: "mandate", code: "MANDATE_REVIEW_ONLY"}]`); chủ chuỗi tự trả bên ngoài và `:reject`/để nguyên.

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| POST | `/m/invoices:upload` | O A | multipart `file` (XML, PDF, ảnh), `message_text?` → `202 {invoice_id, job_id, status}`. Trước khi tạo mới, ingest kiểm **idempotency theo `(tenant_id, sha256)`**: nếu đúng cùng file đã nạp rồi → no-op, trả lại hóa đơn đã có (không tạo trùng, không gắn `DUPLICATE_INVOICE`). Nếu **file khác (`sha256` khác)** trùng khóa `(MST bán, ký hiệu, int(số))` → trả **`409 DUPLICATE_INVOICE`** kèm `existing_invoice_id`, **không lưu** (riêng kênh `email`/`bill_pay` mới lưu kèm `duplicate_of` và Finding đỏ `DUPLICATE_INVOICE` để giữ tín hiệu gian lận). XML không parse được → `422 XML_UNPARSEABLE`, không lưu. PDF/ảnh → lưu, gắn `NON_XML_SOURCE`, số tiền null cho tới khi nhập tay. Ngược lại ingest tạo hóa đơn (`investigating`) và job (`queued`) trong cùng transaction |
| PATCH | `/m/invoices/{invoice_id}/manual-fields` | O A, `If-Match` | `{seller_tax_id, symbol, number, issued_on, total_vnd, vat_total_vnd, lines?}` → `Invoice`. Chỉ cho hóa đơn có `NON_XML_SOURCE`; ghi `manual_fields.entered_by`; tạo job mới (approval cũ nếu có → `superseded`) |
| GET | `/m/invoices` | O A S | lọc `status`, `severity`, `vendor_id`, `store_id`, `reason_code`, `invoice_type`, `issued_from`, `issued_to`, `q` (ký hiệu/số), `source_ref` (mã thư hoặc mã hóa đơn điện nước sim-world đã giao, cho bảng điều khiển demo) → trang `InvoiceSummary` |
| GET | `/m/invoices/{invoice_id}` | O A S | `Invoice` (có `ETag`) |
| GET | `/m/invoices/{invoice_id}/trace` | O A S | `InvoiceTrace`: lịch sử theo thời gian, nhãn và bằng chứng do code dựng; S chỉ xem hóa đơn thuộc quán được giao. Nguồn không đọc được → `503 UPSTREAM_UNAVAILABLE` |
| GET | `/m/invoices/{invoice_id}/document` | O A | file gốc, đúng byte đã lưu, header `Digest: sha-256=…` |
| GET | `/m/invoices/{invoice_id}/findings` | O A | `[Finding]` của job hoàn tất mới nhất; `?job_id=` cho job cũ |
| GET | `/m/invoices/{invoice_id}/jobs` | O A | `[Job]` (mỗi lần điều tra lại là một job) |
| GET | `/m/invoices/{invoice_id}/approval-preview` | O | `ApprovalPreview` (kèm `job_id` của lần điều tra đang xem). Core gọi `POST /gate/evaluate`. Gate không trả lời → `503 UPSTREAM_UNAVAILABLE`, UI khóa nút Duyệt |
| POST | `/m/invoices/{invoice_id}/approval-preview` | O | `{verification: Verification \| null}` → `ApprovalPreview` với `action_hash` phủ `verification` (dùng sau khi gọi lại xác minh). Không tác dụng phụ |
| POST | `/m/invoices/{invoice_id}:approve` | O, step-up | `{intent_hash, job_id, auth_proof, verification?}` → `200 {approval: Approval, invoice: InvoiceSummary}`. Chỉ khi `pending_approval`, hoặc `escrow_held` (hóa đơn 🔴 đã gỡ bằng cọc; chỉ kênh `escrow`). `job_id` khác job hoàn tất mới nhất → `409 INTENT_HASH_MISMATCH` (đã có kết quả điều tra mới). Hóa đơn gắn PO có escrow `held` → approval có `channel = escrow`, core-worker giải ngân khi đủ phiếu nhập. Lỗi khác: `409 INVALID_STATE`; `422 GATE_DENIED`; `403 STEP_UP_REQUIRED`; thiếu `verification` khi bắt buộc hoặc `result ≠ confirmed` → `400 VALIDATION_FAILED` field `verification`. Muốn trả ngay thì gọi `:pay-now` sau khi duyệt |
| POST | `/m/invoices/{invoice_id}:reject` | O | `{reason_code: PRICE_ABOVE_CONTRACT \| PACK_SIZE_CHANGED \| QUANTITY_ABOVE_NORM \| NO_GOODS_RECEIPT \| DUPLICATE_INVOICE \| OTHER, note?}` → `{invoice: InvoiceSummary, adjustment_request: AdjustmentRequest \| null}`. Không soạn/lưu thư và trả `adjustment_request: null` nếu `reason_code = OTHER` hoặc hóa đơn có bất kỳ mã nào trong `FRAUD_INDICATOR_REASON_CODES` (core risk domain). Từ `pending_approval`, `blocked`, `approved`, `scheduled` (hai trạng thái sau: core-worker hủy intent `authorized` với `OWNER_CANCELLED` khi xử lý `invoice.status_changed`; merchant-api không gọi Gate) |
| GET | `/m/invoices/{invoice_id}/adjustment-request` | O A | `AdjustmentRequest`. Query `reason_code?` cùng enum `:reject`: trước từ chối xem trước theo lý do này, mặc định mã điều tra đầu tiên (hoặc `OTHER`); không lưu gì, nội dung khớp thư `:reject` cùng lý do (trừ ghi chú). Đã `rejected`: bỏ qua query, chỉ dùng `rejection_reason_code` đã lưu; thiếu lý do (trước migration 011) → `404 NOT_FOUND`. Không có `vendor_id`, lý do `OTHER` hoặc có mã trong `FRAUD_INDICATOR_REASON_CODES` → 404 kể cả có thư cũ. `DUPLICATE_INVOICE` vẫn soạn thư. Code điền mẫu từ con số tool tính; chi tiết theo lý do đã chọn: `PRICE_ABOVE_CONTRACT` chỉ liệt kê dòng có giá cao hơn hợp đồng (`delta_pct > 0`), `PACK_SIZE_CHANGED` chỉ dòng lệch quy cách hoặc không parse được quy cách, `QUANTITY_ABOVE_NORM` chỉ dòng có `delta_quantity > 0` từ `three_way_match`, dẫn `grn_quantity` nếu có, nếu không dẫn `po_quantity`; không dẫn dòng thiếu tham chiếu hoặc chỉ có `within_norm = false`. Lý do khác hoặc không có dòng phù hợp thì ghi câu lý do; `cited_lines` chỉ gồm dòng đã liệt kê. Chủ chuỗi tự gửi (D3). |
| POST | `/m/invoices/{invoice_id}:schedule` | O A | `{scheduled_for: LocalDate}` → `InvoiceSummary`. Chỉ khi `approved` hoặc `scheduled` (đổi lịch) |
| POST | `/m/invoices/{invoice_id}:pay-now` | O | `{}` → `202 InvoiceSummary`. Chỉ khi `approved`/`scheduled`. Core đặt `scheduled_for` = hôm nay; core-worker chi ở lượt kế tiếp (merchant-api không gọi `/gate/intents`). Kết quả qua `GET /m/events` |
| POST | `/m/invoices/{invoice_id}:cancel-payment` | O | `{}` → `InvoiceSummary`. Từ `approved`/`scheduled` → `pending_approval`; approval → `superseded`; core-worker hủy intent `authorized` với `OWNER_CANCELLED` khi xử lý `invoice.status_changed`; merchant-api không gọi Gate. Đang `paying` → `409 INVALID_STATE` |
| POST | `/m/invoices/{invoice_id}:reinvestigate` | O A | `{}` → `202 {job_id}`. Chỉ khi `pending_approval`, `blocked`, `approved`, `scheduled`, `payment_failed`. Hóa đơn → `investigating`, approval → `superseded`, xếp hàng job `investigate_invoice` mới. Core-worker hủy intent `authorized` với `INVOICE_REINVESTIGATED` khi xử lý `invoice.status_changed`; merchant-api không gọi Gate. Gỡ 🔴 qua F12/F7 thì core tự điều tra lại |

Khi core tự đặt `scheduled_for` sau duyệt, chọn `proposed_pay_on` của treasury, nếu không có thì `due_on`, nếu không có thì hôm nay theo đồng hồ nghiệp vụ. Ngày thứ Bảy/Chủ nhật được lùi về thứ Sáu liền trước để không trễ hạn; nếu thứ Sáu đó trước hôm nay thì dùng hôm nay. Ngày thường giữ nguyên. Lịch người dùng chọn qua `:schedule` giữ nguyên; `:pay-now` vẫn đặt hôm nay. Chưa xử lý ngày lễ Việt Nam.

`verification` dùng schema `Verification`; client **không gửi số điện thoại**, core hiển thị số lưu sẵn đã che trong `approval-preview`. `verification` nằm trong `payload_hash` của `auth_proof`.

## 3. Tiến trình điều tra

| Method | Path | Vai | Kết quả |
|---|---|---|---|
| GET | `/m/jobs/{job_id}` | O A; job `question`: chỉ người hỏi (O A S) | `Job` (job `question`: `subject` chỉ gồm `{conversation_id, message_id}`; người khác nhận `404`) |
| GET | `/m/jobs/{job_id}/events` | O A; job `question`: chỉ người hỏi (O A S) | **SSE**. Sự kiện: `supervisor.step`, `bot.started`, `bot.tool_called`, `bot.finished`, `bot.failed`, `answer.delta` (chỉ hỏi đáp), `job.completed`. Hỗ trợ `Last-Event-ID`. Đóng luồng sau `job.completed`. Chi tiết ở [events.md §3](events.md#3-sse) |
| GET | `/m/events` | O A S | **SSE** mức tenant: `invoice.status_changed`, `notification.created`, `payment.updated`. Cho hàng chờ tự cập nhật |

## 3a. Hỏi đáp với trợ lý (v1)

Người dùng hỏi bằng chữ; agent điều phối trả lời bằng dữ liệu của tenant (và chỉ quán của mình với S). Chỉ-đọc: trợ lý **không** duyệt, chi, sửa dữ liệu. Muốn làm gì thì trợ lý đưa `proposed_actions`, UI hiện nút dẫn tới đúng endpoint ở trên (vẫn step-up như thường).

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| POST | `/m/conversations` | O A S | `{title?, context?: {invoice_id?, purchase_order_id?, bot_id?}}` → `201 Conversation`. `bot_id` (một bot `active` của tenant, khác `chief-accountant`) = **kênh riêng với bot đó**: UI hiện hội thoại dưới tên bot, job `question` chỉ được gọi `ask_<bot_id>` và tool thống kê (gắn đơn còn có ba tool chứng từ trusted theo T14 bên dưới). Bot không tồn tại/không active → `400 VALIDATION_FAILED` field `context.bot_id` |
| GET | `/m/conversations` | O A S | trang `Conversation` của chính người dùng |
| GET | `/m/conversations/{conversation_id}` | O A S | `Conversation` + `messages: [Message]` |
| POST | `/m/conversations/{conversation_id}/messages` | O A S | `{text ≤ 2000 ký tự}` → `202 {message_id, reply_message_id, job_id}`. Tạo job `question`. Theo dõi câu trả lời qua SSE `GET /m/jobs/{job_id}/events` (`answer.delta`, rồi `job.completed`), sau đó `GET` hội thoại để lấy bản đã kiểm trích dẫn |
| POST | `/m/conversations/{conversation_id}:archive` | O A S | `{}` |
| POST | `/m/reports` | O A | `{kind: daily_summary \| spending_by_vendor \| spending_by_store \| price_changes, from, to}` → `202 {report_id, job_id}`. Job `report` |
| GET | `/m/reports/{report_id}` | O A | `Report` |

Câu hỏi người dùng là `trusted` (người trong tenant viết) nhưng câu trả lời luôn hiển thị như `untrusted` (LLM viết). Con số nào không trỏ được tới tool_call bị core gỡ và đánh dấu `unverified`.

Quy tắc hội thoại (v1):
- Hội thoại chỉ người tạo thấy và thao tác (người khác, kể cả O, nhận `404`). Ba `POST` đều cần `Idempotency-Key`; key đã dùng cho hội thoại của người khác → `409 IDEMPOTENCY_KEY_REUSED`.
- `context.bot_id` phải là bot `active` có `task_types` chứa `question`. `context.invoice_id` phải là hóa đơn người tạo được thấy (S: quán được gán), nếu không → `400 VALIDATION_FAILED` field `context.invoice_id` (không tiết lộ hóa đơn có tồn tại).
- Mỗi hội thoại chỉ một câu hỏi đang chờ: còn tin `assistant` `pending` hoặc hội thoại `archived` → `409 INVALID_STATE`. `:archive` không hủy job đang chạy.
- Job `question` mang lịch sử các lượt trước (tin `user` = chữ trusted, tin `assistant` = `{message_id, citations}` đã kiểm) cùng câu hỏi mới, `{role, store_ids}` của người hỏi và `context.invoice_id` của hội thoại (core kiểm lại quyền thấy hóa đơn lúc mở phiên); có `context.bot_id` thì phiên chỉ cấp token cho bot đó.
- Lúc `:complete`: mọi cụm có chữ số trong `text` (số, ngày, mã) chỉ được giữ nếu khớp một giá trị trích dẫn đã tìm thấy trong phần trusted của output tool_call được trích (cùng job, cùng attempt); số so theo giá trị (`125.400.000đ` = `125400000`), ngày/tháng hợp lệ so sau chuẩn hóa (`30/11/2026` = `2026-11-30`, `11/2026` = `2026-11`), cụm khác so đúng chuỗi. Code hiển thị ngày `dd/mm/yyyy`, tháng `mm/yyyy` trước khi stream/kiểm; khoảng ngày viết hai đầu đầy đủ, nguồn tool vẫn ISO. Cụm không khớp được thay bằng `[?]` và ghi vào `unverified_values`; giá trị trích dẫn không khớp bị bỏ khỏi `citations`. Bảng phải trỏ tới tool_call thật của job và attempt đó (không thì bỏ cả bảng); ô và chữ trong bảng kiểm với output của chính tool_call đó. `proposed_actions` chỉ giữ hành động mà mọi `target_ids` thuộc tenant (S: hóa đơn thuộc quán được gán) và vai người hỏi gọi được endpoint đích; `label` do code sinh theo `kind`.
- Job hết lượt thử → tin trả lời `failed` với chữ "Chưa trả lời được."; SSE job vẫn kết thúc bằng `job.completed`, client đọc trạng thái tin qua `GET` hội thoại.
- Tin trả lời và Finding đã chốt có thể có `memory_references` kiểm quyền và thời hạn khi đọc. Giao diện ghi rõ đây là ghi nhớ tham khảo.
- Bật `QUESTION_CONTEXT_ENABLED` để dùng tham chiếu chứng từ đã kiểm qua các lượt. Một tham chiếu rõ hoặc “cái đầu tiên” trong danh sách có thứ tự sẽ được tra lại ở lượt mới. Nếu còn nhiều khả năng hoặc chứng từ hết quyền xem, hệ thống hỏi lại. Hội thoại gắn chứng từ tiếp tục dùng phạm vi của chứng từ đó. Lượt được phân giải theo tham chiếu dùng để đọc thông tin; các đề xuất thao tác từ ngữ cảnh cũ được loại bỏ. Trạng thái SSE `scope_changed` xóa bản nháp đang hiện và yêu cầu tải lại hội thoại.

## 4. Hàng chờ và duyệt hàng loạt

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| GET | `/m/approval-queue` | O A | `?group_by=vendor \| reason_code` → `{groups: [{key, label, count, total_vnd, bulk_approvable_count, invoices: [InvoiceSummary]}]}`. Chỉ gồm `pending_approval` và `blocked`. `label` là tên NCC từ registry hoặc tên mã lý do, không lấy chữ từ hóa đơn |
| POST | `/m/approval-batches:preview` | O | `{invoice_ids: [..] }` (≤ 200) → `201 ApprovalBatchPreview` (lưu 5 phút, có `preview_id`, `mandate_version`). Đủ điều kiện = 🟢 không có mã khác `OK`, ở `pending_approval` trong cả `ask_first` và `auto_pay`, hoặc 🟡 ở `pending_approval` mà mọi mã lý do nằm trong **một** rule `mandate.bulk_approvable` và tổng tiền ≤ `max_amount_vnd` của rule đó. 🔴 và hóa đơn cần xác minh luôn bị loại. Kênh escrow bị loại với `NOT_BULK_APPROVABLE`; `bulk_approvable_count` cũng loại hóa đơn có escrow `held` trên PO. Không mandate hoặc `review_only` → `409 INVALID_STATE`. ID lặp được gộp; ID không thuộc tenant → `404`. |
| POST | `/m/approval-batches` | O, step-up | `{preview_id, auth_proof}` → `201 ApprovalBatch`. Danh sách duyệt = các mục `eligible` đã lưu trong preview; `action_hash` phủ `preview_id` + danh sách đó. Lúc ghi, core **kiểm lại** từng hóa đơn (hash, trạng thái, mandate còn cùng version); mandate đã đổi → `409 INVALID_STATE` (`errors: [{field: "mandate", code: "MANDATE_CHANGED"}]`), xin preview mới. Mỗi approval ghi `mandate_version`; Gate kiểm lại lần nữa. Hóa đơn nào đổi hash từ lúc preview bị `excluded`, các hóa đơn còn lại vẫn duyệt. Preview gắn người tạo, dùng một lần; hết hạn/đã dùng → `409 INVALID_STATE`. Giữ cả mục bị loại ban đầu trong kết quả; Gate DENY → `GATE_DENIED`, Gate không kết nối → `503` và rollback toàn batch. |
| GET | `/m/approval-batches/{batch_id}` | O A | `ApprovalBatch` |
| GET | `/m/summaries/daily` | O A | `?date=` → `{date, auto_paid: {count, total_vnd}, bulk_approved, single_approved, pending: {count, total_vnd}, blocked_count, failed_payments: [InvoiceSummary]}` |

## 5. Mandate và tự chi

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| GET | `/m/platform-limits` | O A | `PlatformLimits` từ policy đang active; không đọc được → `503 UPSTREAM_UNAVAILABLE` |
| GET | `/m/mandate` | O A | `Mandate` hiện hành, hoặc `404` nếu chưa ký (mặc định `review_only`) |
| GET | `/m/mandates` | O | `[Mandate]` lịch sử version, mới nhất trước |
| POST | `/m/mandates` | O, step-up | `{mode, limits, auto_pay_vendor_ids, channel_rules, bulk_approvable, auto_pay_window, auth_proof}` → `201 Mandate` (version mới). Vượt trần → `422 MANDATE_ABOVE_PLATFORM_CEILING`; `bulk_approvable` chứa mã đỏ → `422 VALIDATION_FAILED` |
| GET | `/m/auto-pay-suspensions` | O A | `[AutoPaySuspension]` đang hiệu lực (QT-03) |
| POST | `/m/auto-pay-suspensions/{vendor_id}:lift` | O, step-up | `{auth_proof}` → `AutoPaySuspension` |

## 6. Nhà cung cấp và tài khoản

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| GET | `/m/vendors` | O A | lọc `q`, `status` → trang `MerchantVendorSummary` = `Vendor` + `account_status` (`verified` nếu có TK đã xác minh, else `escrow_only`, else `null`) |
| POST | `/m/vendors` | O, Idempotency-Key | `{invoice_id, phone_on_file, email?}` → `201 Vendor` (không có TK). Code chỉ lấy tên/MST từ trường người bán đã phân tích của hóa đơn, không nhận tên/MST hay TK nhập tay. MST đã có trong tenant → `200 Vendor` hiện có, không đổi liên hệ. Liên kết `invoice.vendor_id` và xếp hàng điều tra lại trong cùng giao dịch theo quy tắc `:reinvestigate`; thiếu MST/tên → `400 VALIDATION_FAILED`, hóa đơn khác tenant → `404 NOT_FOUND`. Số gọi lại do chủ chuỗi lấy từ hợp đồng, không lấy từ hóa đơn/tin nhắn. Audit `vendor.created` khi tạo mới và `invoice.vendor_linked`. Đăng ký không cấp quyền chi; F12 và tạo cọc vẫn yêu cầu step-up riêng |
| POST | `/m/vendors/{vendor_id}:change-phone` | O, step-up | `{phone_on_file, source_note, auth_proof}` → `Vendor`. SĐT lưu sẵn là mốc tin cậy của gọi lại xác minh nên chỉ đổi bằng xác thực mạnh; không bao giờ lấy từ hóa đơn/tin nhắn |
| GET | `/m/vendors/{vendor_id}` | O A | `Vendor` + `accounts: [VendorAccount]` + `contracts: [VendorContract]` |
| POST | `/m/vendors/{vendor_id}/account-changes` | O A | `{target_status: verified \| escrow_only, proposed_account: {bank_code, account_number, account_name}, origin}` → `201 VendorVerification (pending)`. Core kiểm `account_name` trùng tên NCC sau chuẩn hóa (bỏ dấu, `đ→d`, `&→VA`, chữ hoa, ký tự không phải chữ/số thành khoảng trắng, gộp khoảng trắng, quy hình thức pháp lý về một dạng: `CTY`→`CONG TY`, `CTCP`→`CONG TY CO PHAN`, `CP`→`CO PHAN`, `TNHH`↔`TRACH NHIEM HUU HAN`); không trùng (gồm TK cá nhân) → `422 VALIDATION_FAILED` (`errors: [{field: "proposed_account", code: "PERSONAL_ACCOUNT_NOT_ALLOWED"}]`). MST không kiểm được bằng code (tra tên TK chỉ trả tên): người gọi lại số lưu sẵn xác nhận |
| GET | `/m/vendor-verifications` | O A | lọc `status`, `vendor_id` |
| GET | `/m/vendor-verifications/{verification_id}` | O A | `VendorVerification` |
| POST | `/m/vendor-verifications/{verification_id}:record-callback` | O A | `{result: confirmed \| not_reachable \| denied_by_vendor, note?}` → `VendorVerification`. Số đã gọi luôn là `phone_on_file`; client không gửi số. Bắt buộc với `target_status = verified` |
| POST | `/m/vendor-verifications/{verification_id}:approve` | O, step-up | `{auth_proof, evidence_note?}` → `{verification, account: VendorAccount}`. `verified` cần callback `confirmed`, TK `bank_account` `verified` cũ của NCC chuyển `retired` (bất biến: mỗi NCC tối đa một TK ngân hàng `verified`; TK `card_merchant` không đổi), hóa đơn `blocked` vì `PAYEE_CHANGE_REQUEST` của NCC → điều tra lại. `escrow_only` cần ghi chú bằng chứng (`origin` + note), **không** đụng TK `verified` hiện có và không gỡ khóa hóa đơn. Phát `vendor_account.changed` |
| POST | `/m/vendor-verifications/{verification_id}:reject` | O | `{note?}` → `VendorVerification (rejected)`, `note` lưu vào `decision_note`. Chỉ khi `pending`, khác → `409 INVALID_STATE` |
| GET | `/m/vendor-contracts` | O A | lọc `vendor_id` |
| POST | `/m/vendor-contracts` | O A | `{vendor_id, valid_from, valid_to?, items: [ContractItem không id]}` → `201 VendorContract (draft)` |
| POST | `/m/vendor-contracts/{contract_id}:activate` | O, step-up | `{auth_proof}` → `VendorContract (active)`. Hợp đồng cũ cùng NCC chồng thời gian → `ended`. Giá hợp đồng là mốc so giá cho tự chi nên chỉ chủ chuỗi kích hoạt |
| GET | `/m/vendor-contracts/{contract_id}` | O A | `VendorContract` |

## 7. Chứng từ vận hành

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| GET | `/m/stores` | O A S | `[Store]` (S chỉ thấy quán của mình) |
| GET | `/m/purchase-orders` | O A S | lọc `vendor_id`, `store_id`, `status` → trang `MerchantPurchaseOrder` = `PurchaseOrder` + `vendor_name`, `store_name`, `lines[].name` (tên hàng theo hợp đồng NCC `active` hiệu lực ngày tạo PO, `valid_from` mới nhất thắng; chi tiết `GET /m/purchase-orders/{id}` cũng kèm các trường này). Web hiện dòng PO là "đặt <ngày tạo>" vì không có ngày giao dự kiến; pane đơn nhập có nút xác nhận nhận hàng (`POST /m/goods-receipts`) cho O và S đúng quán |
| POST | `/m/purchase-orders` | O A S | `{vendor_id, store_id, lines}` → `201 PurchaseOrder`. Core tính `total_vnd` |
| GET | `/m/purchase-orders/{purchase_order_id}` | O A S | `PurchaseOrder` + `goods_receipts` + `invoices` liên quan |
| POST | `/m/purchase-orders/{purchase_order_id}:cancel` | O A | `{reason}` → `PurchaseOrder (cancelled)`. Có escrow `held` → core-worker `:refund {reason: ORDER_CANCELLED}`. Đã có phiếu nhập → `409 INVALID_STATE` |
| POST | `/m/goods-receipts` | S (quán của mình), O | `{purchase_order_id, store_id, lines}` → `201 GoodsReceipt`. Phát `goods_receipt.confirmed`; core-worker kiểm điều kiện giải ngân escrow và điều tra lại hóa đơn đang chờ `NO_GOODS_RECEIPT` |
| GET | `/m/goods-receipts` | O A S | lọc `purchase_order_id`, `store_id` |
| POST | `/m/expense-records` | O A | `{store_id?, amount_vnd, payee_name, reason, spent_on}` → `201 ExpenseRecord`. Không bao giờ sinh lệnh chi (QT-05) |
| GET | `/m/expense-records` | O A | lọc `month=YYYY-MM` → trang + `{month_total_vnd}` để lập bảng kê |
| GET | `/m/wallet` | O A | `{balance_vnd, as_of}` (core đọc `GET /sim/rails/wallets/{wallet_id}`) |

Danh sách PO và phiếu nhập dùng `{items, next_cursor}`. Khi ghi, S chọn quán được gán (quán khác → `403 ROLE_NOT_ALLOWED`). Khi đọc chi tiết PO ngoài phạm vi → `404 NOT_FOUND`.

Tạo PO gửi mỗi dòng `{sku, quantity}` với số lượng dương. Core lấy giá của mỗi SKU từ hợp đồng `active` còn hiệu lực tại ngày tạo theo giờ Việt Nam, ưu tiên `valid_from` mới nhất, rồi tính tổng gồm VAT và làm tròn đến đồng (`ROUND_HALF_UP`). Thiếu giá hợp đồng hoặc dòng không hợp lệ → `400 VALIDATION_FAILED`.

Phiếu nhập ghi số lượng thực nhận dương theo `pack_spec` cho SKU có trong PO và phải cùng quán với PO. Xác nhận phiếu nhập chuyển PO từ `open` sang `received`. Chỉ hủy PO `open` chưa có phiếu nhập. Core lưu `reason` trong nhật ký thao tác `purchase_order.cancelled`.

## 8. Cọc tạm giữ (F7)

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| POST | `/m/escrows` | O, step-up | `{purchase_order_id, vendor_account_id, amount_vnd, expires_on, source_invoice_id?, auth_proof}` → `201 Escrow` (`held` hoặc `pending`). `amount_vnd ≤ PO.total_vnd`. `source_invoice_id` = hóa đơn 🔴 dẫn tới cọc; nó chuyển `escrow_held` khi nhận `escrow.held`. Core tạo approval (`purchase_order_id`, `method = single`, `channel = escrow`, số tiền, TK) rồi gọi `POST /gate/escrows {approval_id, expires_on}`. `action_hash` lấy từ `POST /gate/evaluate` dạng escrow, trả qua `GET /m/purchase-orders/{purchase_order_id}/escrow-preview`. `vendor_account_id` phải ở `verified` hoặc `escrow_only` và thuộc NCC của PO |
| GET | `/m/purchase-orders/{purchase_order_id}/escrow-preview` | O | `?vendor_account_id=&amount_vnd=` → `{intent_hash, action_hash, gate_decision, gate_reasons, expires_at}` |
| GET | `/m/escrows` | O A | lọc `status`, `vendor_id` |
| GET | `/m/escrows/{escrow_id}` | O A | `Escrow` |

Giải ngân: khi NCC gửi hóa đơn giao hàng cho PO, hóa đơn đó được điều tra bình thường và chủ chuỗi **duyệt nó** (`:approve`, kênh `escrow`). Khi có cả approval đó và phiếu nhập, core-worker gọi `POST /gate/escrows/{id}:release {approval_id, goods_receipt_id}`; hóa đơn giải ngân → `paid`. Nếu hóa đơn 🔴 ban đầu chính là hóa đơn giao hàng thì nó là hóa đơn giải ngân (sau khi gỡ nguyên nhân bằng escrow, F7); nếu khác, hóa đơn ban đầu → `rejected`. Hoàn cọc: core-worker khi quá `expires_on` hoặc PO bị hủy; hóa đơn ban đầu → `rejected`. Core-worker nhận biết bằng cách quét cọc `held` có PO `cancelled` hoặc `expires_on` đã qua mỗi vòng. `GET /m/escrows` đọc danh sách từ chỉ mục của core rồi lấy từng `Escrow` từ Gate; `GET /m/invoices/{id}` trả `escrow` của cọc mà hóa đơn dẫn tới hoặc cùng PO. `escrow-preview` kiểm số tiền và TK như `POST /m/escrows` (`400 VALIDATION_FAILED`) và tính `action_hash` với `action = create_escrow`, `resource_id = purchase_order_id`, `payload_hash` như duyệt hóa đơn không có `verification`.

## 9. Bot và skill (F5)

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| GET | `/m/tools` | O A | `[ToolDefinition]` = registry ∩ `tool_grants` của tenant (không có handler) |
| GET | `/m/reason-codes` | O A | `[{code, floor_severity, ceiling_severity \| null, qt03: boolean, description}]` |
| GET | `/m/skills` | O A | skill hệ thống + của tenant |
| POST | `/m/skills` | O A | `{name, content_md}` → `201 Skill (version 1)` |
| POST | `/m/skills/{skill_id}/versions` | O A | `{content_md}` → `201 Skill` |
| GET | `/m/bots` | O A S | `[Bot]` hệ thống + của tenant, kèm mọi `BotVersion` (manifest chứa `required_for`), trạng thái; mảng trực tiếp như `/m/tools` |
| POST | `/m/bots` | O A | `{manifest: BotManifest}` → `201 Bot (draft)` |
| GET | `/m/bots/{bot_id}` | O A | `Bot` + lịch sử version |
| POST | `/m/bots/{bot_id}/versions` | O A | `{manifest}` → `201 Bot` (version mới ở `draft`; version đang `active` vẫn chạy) |
| POST | `/m/bots/{bot_id}:submit` | O A | `{}` → `Bot (pending_review)` hoặc `422 BOT_MANIFEST_INVALID {errors: [BotValidationError]}` |
| POST | `/m/bots/{bot_id}:approve` | O, step-up | `{version, auth_proof}` → `Bot (active)` |
| POST | `/m/bots/{bot_id}:reject` | O | `{version, note?}` → `Bot (draft)` |
| POST | `/m/bots/{bot_id}:disable` | O | `{}`. Bot bắt buộc (`required_for`) hoặc `scope = system` → `409 INVALID_STATE` |
| POST | `/m/bots/{bot_id}:enable` | O | `{}` |
| POST | `/m/bots/{bot_id}:archive` | O | `{}` (thay cho xóa) |

## 10. Thông báo

| Method | Path | Vai | Kết quả |
|---|---|---|---|
| GET | `/m/notifications` | O A S | lọc `unread=true` → trang `Notification` |
| POST | `/m/notifications/{notification_id}:read` | O A S | `204` |

## 11. Demo

| Method | Path | Điều kiện | Tác dụng |
|---|---|---|---|
| POST | `/m/demo:reset` | `DEMO_MODE=true`, vai O | `{}` (tùy chọn) → `200 {reset_at: Timestamp, counts: object}` (đồng bộ với `/sim/scenario:reset`). Thứ tự: `POST /gate/demo:reset?check_only=true` (còn khoản chi đang chạy → `409`, chưa đụng gì) → `POST /sim/scenario:reset` với `empty_inbox: true, living_demo: true` (T16: lô sáng + chat gốc) → `POST /gate/demo:reset` (khôi phục ledger lịch sử) → nạp lại seed core + living demo (386 lịch sử, 18 chứng từ `new`). Bước nào lỗi → `503` nói rõ phần chưa đặt lại, không trả `200` khi mới đặt lại một phần; số chứng từ sim-world khác spec sau bước 1 cũng là `503`. Gate còn khoản chi chờ ngân hàng → `409` (sim đã khôi phục, Gate và core chưa đụng). Timeout ở một bước → `503` "chưa rõ đã đặt lại hay chưa". Một lần reset tại một thời điểm (đang chạy → `409`); gọi lại cùng `Idempotency-Key` trong 10 phút sau khi thành công trả lại kết quả đầu, không xóa lần nữa (bộ nhớ trong tiến trình merchant-api). Ngoài demo endpoint này **không được mount** (trả `404`) |

T10d6: Khoảng ngày/tháng với dấu gạch ngang được chuẩn hóa thành hai đầu “đến” trước khi kiểm, kể cả trong trích dẫn. Trích dẫn sai bị bỏ; `unverified_values` chỉ ghi giá trị bị thay bằng `[?]` trong nội dung hiển thị. Khi chưa so được giá theo tháng, code nêu `with_history_count` trên `series_count`, chỉ kết luận vượt hợp đồng cho mặt hàng có dữ liệu.

## T11a — số liệu tiền thật (O A)

- `GET /m/payments?from=YYYY-MM-DD&to=YYYY-MM-DD`: `PaymentHistoryResponse`, toàn bộ khoản thực trả trong kỳ, không phân trang.
- `GET /m/statistics?from=&to=`: `StatisticsResponse`, cùng tập khoản chi và tổng tiền với tool `spending_summary`; kèm hai nhóm riêng `pending` / `blocked` và chứng từ `pending_invoices` / `blocked_invoices`. Hai nhóm này lọc theo ngày nhận hóa đơn trong kỳ, không phải khoản đã chi.
- Chi = Gate settled / escrow_released + công nợ paid trước PayMatch, theo ngày thanh toán giờ Việt Nam, chống trùng tại module payment_history dùng chung với tool. Không gồm giữ cọc, hoàn cọc, khoản chưa trả hay chi ngoài hóa đơn. Lỗi nguồn chi → 503, không trả tổng thiếu. Mỗi khoản có source_label, số hóa đơn, NCC, ngày trả. Công nợ trước PayMatch có thể không có hóa đơn hiện hành để mở.
- `/m/summaries/daily?date=`: auto_paid là khoản Gate đã trả trong ngày với approval_method mandate ghi trên ledger (không suy từ approval hiện tại); bulk_approved / single_approved là duyệt theo ngày tạo approval, approval active hoặc consumed; loại revoked/superseded, không khẳng định đã chi. pending / blocked và failed_payments là trạng thái hiện tại, không giới hạn ngày nhận; kèm chứng từ và payments để đối chiếu.
- `/m/expense-records?month=YYYY-MM`: toàn bộ bảng kê tháng (next_cursor null), tổng từ backend; store_name và recorded_by là tên hiển thị (không phải id). POST cần Idempotency-Key, amount > 0, tên/lý do không trắng, spent_on không sau ngày nghiệp vụ Việt Nam. Không tạo payment, intent hay approval.
- Thống kê hiện ngay bằng code; “Nhờ trợ lý nhận xét” mở hội thoại Kế toán trưởng với câu hỏi soạn sẵn cho kỳ đang chọn, người dùng gửi qua đường gửi hỏi đáp hiện có, không tạo report job.
- Với chủ chuỗi và kế toán, trích dẫn từ `spending_summary` và `payment_history` mở màn thống kê hoặc lịch sử chi đúng kỳ đã truy vấn (`citations[].source.open.from` và `to`, ngày ISO). Nếu nguồn không có cả hai ngày hợp lệ thì dùng kỳ mặc định của màn đích. Quản lý quán vẫn xem nhãn nguồn nhưng không mở được các màn tiền toàn chuỗi.
- UI dùng dự phóng bảy ngày do code tính; không có doanh thu dự đoán hoặc số dư sau từng giao dịch.

- DailySummaryResponse thêm `approved_invoices` (chứng từ, số tiền, ngày nhận, method_label tiếng Việt, approved_at) làm bằng chứng cho tổng duyệt; tổng tự chi đối chiếu payments trong ngày.

- Ngày nhận hóa đơn lấy từ invoice_documents.received_at. Nếu bất kỳ hóa đơn trong nhóm chờ/bị chặn chưa có tổng tiền, MoneyInvoice.amount_vnd và MoneyCount.total_vnd trả null (không giả là 0); count vẫn là số chứng từ thật. UI ghi rõ chưa đủ số tiền.

- Chỉ lọc nội dung hệ thống/model: thẻ và định danh nội bộ đã biết (reason code, id có tiền tố, bot/tool, snake_case trong danh mục). Không đoán nghĩa từ lạ. Email, URL, tên tệp và dữ liệu nghiệp vụ/người dùng (tên, ký hiệu, số, lý do, tin nhắn, nguyên văn, thư điều chỉnh, CSV) giữ nguyên. Enum dịch nguyên giá trị tại trường đọc, không regex trên văn xuôi.

- Tổng nhóm chờ/bị chặn là tổng số tiền trên chứng từ, giữ dấu âm của hóa đơn điều chỉnh đang bị chặn; không gọi là tiền đã tiết kiệm hay đã chi.

- DailySummaryResponse.auto_paid_payments chỉ gồm bằng chứng khoản tự chi đã trả trong ngày. Các tổng duyệt chỉ tính approval có invoice_id; không tính approval tạo cọc cho PO chưa có hóa đơn.

## T11a2 — khôi phục nguồn dữ liệu tiền (O A; G nhận 403)

- StatisticsResponse thêm `by_vendor` (gộp vendor_id, tên, amount_vnd, share_pct, invoice_count), `by_day` (mọi ngày trong kỳ, amount_vnd, height_pct so với ngày cao nhất, invoice_count). Cả hai tính từ chính `payments` đã chống trùng; share_pct = 0 nếu tổng chi bằng 0. `rejected`/`rejected_invoices` riêng với blocked; theo ngày nhận trong kỳ. Không gọi là tiết kiệm.
- `GET /m/cash-flow`: CashFlowResponse, bảy ngày bao gồm hôm nay Việt Nam đến hết ngày +6; “7 ngày tới” trên UI và trợ lý dùng cùng cửa sổ. balance_vnd/as_of từ ví; days gồm các ngày due_on trong cửa sổ, ngày quá hạn gộp hôm nay. Chỉ các trạng thái new, investigating, pending_approval, auto_pay_eligible, approved, scheduled, paying, payment_failed có số tiền >0 hoặc chưa biết; loại hóa đơn đã có thanh toán thực trong cả Gate và công nợ trước PayMatch. Không dùng ngày đề xuất của LLM. `due` và `remaining_vnd` = balance - due; số tiền thiếu → null, không giả là 0. blocked gồm mọi hóa đơn chưa trả bị chặn, kể cả ngoài cửa sổ và chưa có hạn; mỗi dòng có due_on nullable, không bao giờ là chờ duyệt. `undated`/`undated_invoices` riêng cho hóa đơn chưa có hạn, không tính vào due. Giữ bằng chứng invoice_id để mở chứng từ, tên/số/ngày nhận trên mỗi dòng. Không trừ cọc lần nữa khỏi số dư ví.
- `GET /m/auto-pay-budget`: AutoPayBudgetResponse, ngày Việt Nam, as_of từ clock; đọc Gate.get_daily_budget và dùng auto_pay_remaining_vnd (limit - used - reserved, sàn 0). Không suy ra từ chi thủ công hoặc tổng đã trả.
- `GET /m/price-trends`: MerchantPriceTrends, gọi nguyên use case price_trend mặc định (sáu tháng), không qua LLM. UI hiện mặt hàng, NCC, tháng, giá theo đơn vị cơ sở và độ tăng đã tính; nút hỏi trợ lý tra chứng từ. Không có dữ liệu so sánh phải ghi rõ comparison_note.
- Cọc đang giữ đọc `GET /m/escrows?status=held`, theo cursor đến hết; không cộng vào chi đã trả. Mỗi dòng nêu số tiền, ngày tạo/hết hạn, mở PO/chứng từ nguồn. Lỗi từng nguồn hiển thị riêng và có tải lại.

### T11a5 — clock và truy vấn hữu hạn
`GET /m/business-clock` (O/A/SM) trả `{today, now, money_max_range_days}` từ backend Clock, múi giờ Việt Nam. UI chờ tải, không dùng ngày máy cho mặc định/giới hạn nghiệp vụ. `MONEY_MAX_RANGE_DAYS` mặc định 366 ngày (bao gồm hai đầu); /m/statistics và /m/payments vượt giới hạn trả 400 VALIDATION_FAILED với lý do tiếng Việt. UI dùng cùng giới hạn trước khi gửi và giới hạn số ngày vẽ biểu đồ.
Duyệt trong ngày gồm active/consumed theo created_at, loại revoked/superseded; tự chi theo thời điểm thực trả và phương thức ledger. Mỗi thẻ dòng tiền nêu phạm vi. Bản nháp chat được giữ khi chuẩn bị câu hỏi; khoản ghi sổ chưa rõ kết quả cho phép dừng khôi phục, giữ yêu cầu cũ để đối chiếu bảng kê trước khi tạo khoản mới.

Payment history includes nullable `rail_txn_id` and `transfer_memo` from the owning ledger/intent. Missing historical metadata remains null; CSV exports empty cells.

### T11b — nhập tay và file gốc

`manual-fields` yêu cầu `Idempotency-Key`, replay trước kiểm `If-Match`; thiếu/sai ETag trả `412 PRECONDITION_FAILED`. Không sửa hóa đơn đã chi, đang chi, đã từ chối, giữ cọc hoặc có job queued/running (`409 INVALID_STATE`). Chặn trùng khóa MST/ký hiệu/số trong tenant (`409 DUPLICATE_INVOICE`). Tra lại danh bạ NCC theo MST người bán trong tenant (không có thì vendor_id null), chuẩn hóa ký hiệu như ingest. Giữ `NON_XML_SOURCE`, ghi người và thời điểm nhập, xóa lịch chi, thay approval và tạo job mới trong cùng transaction. Mỗi lần nhập ghi audit `invoice.manual_fields_updated` với người nhập, snapshot hóa đơn/dòng trước, payload nhập và version mới; replay không thêm audit, lỗi rollback cả lịch sử. `lines` theo schema ManualInvoiceFields: bỏ qua giữ nguyên, [] xóa dòng, server cấp mã dòng. Form 3A cạnh chứng từ, giữ bản nháp riêng từng người/tenant/hóa đơn, tải lại khi xung đột rồi xác nhận gửi; tiến độ đọc từ jobs. `Digest` dùng SHA-256 base64. Viewer chỉ nhận XML/PDF/ảnh được hỗ trợ, không chạy HTML hoặc SVG; ảnh/PDF không suy diễn điểm tô.

T11b5: `:approve`, `:schedule` và `:pay-now` từ chối `total_vnd = null` bằng 409 `INVALID_STATE`, lý do “Nhập số liệu từ ảnh hoặc PDF trước khi duyệt hoặc chi tiền.”; không gọi Gate hay tạo approval/lịch chi.

T11b5: danh sách và chi tiết hóa đơn trả `original_filename`, `received_at` từ `invoice_documents` (nullable nếu không có metadata). UI bổ sung tên file và thời gian nhận khi chưa nhập số liệu (`total_vnd = null`); không dùng thời gian tải trang hoặc `updated_at`.

T11b6: GET chi tiết và PATCH manual-fields trả `MerchantInvoice` trong core-merchant.yaml; metadata file chỉ thuộc phản hồi merchant (`InvoiceSummary`, `MerchantInvoice`), không thuộc `Invoice` dùng chung hoặc internal-api. Tên file là chữ không tin cậy: UI escape, không chuyển cho agent hay dùng làm chỉ dẫn.

T11b9: Merchant InvoiceSummary bổ sung `source` từ `core.invoices.source` (ingest). Khi chưa có số hóa đơn: `upload` giữ nguyên tên file; `bill_pay` hiển thị “Hóa đơn MoMo”, `email` là “Chứng từ qua email”, `scenario` là “Chứng từ mô phỏng”, thiếu nguồn là “Chứng từ tải lên”. Không suy đoán nguồn từ tên file. Không nối phần ký hiệu/số trống. Invoice/internal payload giữ nguyên.

### T11c1 — Truy vết hóa đơn

`GET /m/invoices/{invoice_id}/trace` → `InvoiceTrace {items: [{at, actor, description, evidence: {source, document, facts, amount_vnd}}]}`. O/A và S được giao quán như chi tiết hóa đơn; khác tenant/quán trả 404. Code ghép chứng từ nhận, mọi job/lần thử và Finding (kể cả đã thay thế), lời gọi tool theo job điều tra, nhập tay/audit, duyệt/thay thế, sự kiện hóa đơn (gồm từ chối), lệnh chi/kết quả từ Gate, xác minh có origin đúng hóa đơn, cọc cùng PO. Thứ tự nhân quả: `core.outbox.seq`, thứ tự job, rồi bước trong job (xếp hàng → bắt đầu → tra cứu → kết luận → kết thúc); thời điểm chỉ để hiển thị, không so đồng hồ lease với đồng hồ nghiệp vụ. Mỗi dòng trong job có `investigation: {number, replaced}` (ngoài job: null), UI nhóm và ghi “Lần điều tra N”, “Đã thay thế”. Nhập tay nằm trước sự kiện chuyển sang điều tra cùng giao dịch, giữa hai job. Tra cứu cùng tool/job gộp một dòng với số lượt và nhãn nguồn; trạng thái giữ cả từ/sang; trạng thái lệnh chi hiện tại chỉ xuất hiện một lần. Actor ingest là PayMatch. Finding merchant dịch trường số tiền/quyết định chi/tra cứu bắt buộc và bỏ thông báo lỗi tool thô; dữ liệu lưu và payload agent giữ nguyên. Không suy đoán người từ chối nếu sự kiện không lưu người; dùng “PayMatch”. Bằng chứng mở tại dòng, ghi nguồn/chứng từ/thời điểm và dữ kiện code tính; không xuất payload thô, note, reason/model text. Tên người dùng và tên file do người dùng tải lên giữ nguyên; chứng từ nguồn khác dùng tên hóa đơn thay tên file hệ thống. Bot/tool/trạng thái/lý do ánh xạ nhãn tiếng Việt. Gate lỗi hoặc thiếu lệnh đã liên kết → 503, không giả lịch sử rỗng. UI phân biệt đang tải/lỗi (thử lại)/rỗng, giữ dữ liệu khi tải lại nền; ngày giờ Việt Nam. Không đổi payload nội bộ/agent.

T12b: `MerchantInvoice` thêm `rejection` tùy chọn nullable `{reason_code, at}`: chỉ có khi `status = rejected`; `reason_code` là `core.invoices.rejection_reason_code` (UI hiện nhãn tiếng Việt), `at` là thời điểm sự kiện `invoice.status_changed` sang `rejected` gần nhất. Ghi chú tự do của chủ chuỗi và trạng thái "đã gửi tín hiệu ẩn danh" không trả: core không lưu ghi chú, còn `indicator.flagged` là sự kiện mạng lưới (`tenant_id` NULL) mà vai merchant không đọc được.

T12c (F7): `POST /m/invoices/{invoice_id}:link-purchase-order` (O, Idempotency-Key) `{purchase_order_id}` → `200 MerchantInvoice`. Chỉ khi hóa đơn chưa gắn đơn và ở `investigating`/`pending_approval`/`blocked` (khác → `409 INVALID_STATE`); đơn phải `open`, cùng NCC, có cọc `held` (khác → `400 VALIDATION_FAILED` field `purchase_order_id`). Ghi audit `invoice.purchase_order_linked`. Ingest tự gắn khi NCC có đúng một đơn như vậy và tổng bằng đúng số tiền cọc. UI liệt kê đơn chọn được từ `GET /m/escrows?status=held&vendor_id=`.

T12c siết (01/12): ingest chỉ tự gắn khi NCC có đúng một cọc `held` tại cùng quán với hóa đơn (quán không do hóa đơn tự nêu → không tự gắn) và tổng hóa đơn bằng đúng số tiền cọc (`approval.amount_vnd` của cọc, số Gate sẽ giải ngân); không có dung sai. Hóa đơn không tự nêu quán (chỉ được gán bếp trung tâm mặc định) không bao giờ tự gắn. Gắn tay từ chối khi khác quán hoặc tổng hóa đơn khác số cọc (`detail` nêu chênh lệch), hoặc khi đã có approval `active`. `POST /m/invoices/{invoice_id}:unlink-purchase-order` (O, Idempotency-Key, `{}`) gỡ đơn trước khi duyệt, audit `invoice.purchase_order_unlinked`. UI chọn đơn hiện quán, ngày và hàng của đơn cùng số cọc.

T12b kiểm cuối (01/12): `MerchantInvoice.brief_outdated` (chuỗi hoặc null) — câu tiếng Việt do code viết khi có finding hệ thống (`job_id` null, ví dụ cảnh báo chéo) hoặc phiếu nhập của đơn gắn với hóa đơn được xác nhận sau thời điểm viết tờ trình; UI hiện cạnh tờ trình. Hóa đơn gắn đơn có cọc: `allowed_actions` không có `schedule`/`pay_now`, `:schedule`/`:pay-now` trả `409 INVALID_STATE`. `payment` của hóa đơn `paid` là intent `settled` gần nhất (không phải intent bị từ chối mới hơn); hóa đơn trả bằng giải ngân cọc lấy biên nhận từ `GET /m/escrows/{id}`.

### V2a — "Hôm nay có gì?" và nguồn đầu vào (30/11/2026)

- `GET /m/sources?type=email|utility_bill|chat|upload&limit=&cursor=` (O, A, S): chỉ đọc toàn bộ đầu vào thô PayMatch đã nhận — email, hóa đơn điện nước (gồm cả bill chưa có XML; nếu nguồn ngoài không trả thời gian nhận thực thì `received_at = null` và trả `period_label` để UI hiển thị dưới nhãn `"Kỳ hóa đơn"`, không giả ngày cuối kỳ là ngày nhận), tin nhắn Zalo, tệp tải lên — mỗi mục gắn hóa đơn sinh ra chỉ khi có khóa khớp thật (`core.invoice_messages.invoice_id` / `external_message_id`, hoặc `bill_pay` khớp `source_ref` `filename = <bill_id>.xml`; không đoán nối theo số điện thoại) và trả `sender`, `title`, `content` dưới dạng `UntrustedText` (`provenance = untrusted`) kèm `untrusted_notice`, tách hẳn khỏi số liệu tin cậy và không bao giờ render HTML. O/A đọc dữ liệu `core` (`invoice_messages`, `invoices`, `invoice_documents`) gộp toàn bộ các trang thư, hóa đơn điện nước và Zalo từ `sim-world` trong giới hạn cấu hình `SIM_SOURCE_MAX_PAGES` (nếu vượt giới hạn thì trả `truncated = true` kèm `truncation_notice` nêu rõ số mục mới nhất đang hiện, không im lặng cắt bớt; mỗi `mailbox` và `wallet_id` thuộc duy nhất một tenant theo migration `018`, kiểm lại quyền sở hữu tenant ở lớp đọc ngoài; luôn tính `counts` trên đủ bốn loại kể cả khi có lọc `type`; `cursor` chỉ nhận tối đa 9 chữ số ASCII, quá dài trả `400 VALIDATION_FAILED`; nguồn ngoài lỗi → `503 UPSTREAM_UNAVAILABLE`, không giả rỗng). S chỉ thấy nguồn gắn hóa đơn có `store_id` thuộc quán được gán (không thấy hóa đơn `store_id = null`, không thấy thư/bill/Zalo chưa gắn hóa đơn của tenant).
- `GET /m/digest?date=YYYY-MM-DD&due_days=7` (O, A, S): chỉ đọc, toàn bộ do code tính theo ngày nghiệp vụ (mặc định đồng hồ backend `/m/business-clock`, giờ VN; `due_days` 1..30, mặc định 7): hóa đơn mới trong ngày theo nguồn (`new_by_source`), phân bổ màu và tổng tiền (`by_severity`), khoản tự chi đã trả trong ngày từ Gate (`auto_paid_today` + `auto_paid_payments`), hóa đơn bị chặn hiện tại kèm nhãn lý do tiếng Việt từ Finding và `POST /gate/evaluate` (`blocked` + `blocked_invoices`), hóa đơn chờ duyệt hiện tại kèm hướng dẫn vai O/A/S theo P1 và danh sách đủ điều kiện duyệt lô do code chọn theo P2 với đúng quy tắc của `POST /m/approval-batches:preview` (`bulk_exclusion` + `POST /gate/evaluate` + job điều tra `completed`) (`awaiting_approval`, `bulk_eligible`, `bulk_eligible_invoice_ids`, `approval_guidance`, `can_approve`, `can_bulk_approve`), và hạn trả N ngày tới so với số dư ví theo P4 (`due_vs_balance` gồm `days[]` với `height_pct` để vẽ biểu đồ). Đánh giá Gate trong một lượt chạy song song có ngân sách thời gian từ cấu hình (`GATE_EVAL_BUDGET_SECONDS`, `GATE_EVAL_MAX_CONCURRENCY`) và dùng chung cache trong request. Ký hiệu/số hóa đơn trong digest được lọc qua `sanitize_supervisor_symbol`/`sanitize_supervisor_number` trước khi trả ra tool tin cậy `daily_digest`. Với S: chỉ tính trên hóa đơn/khoản chi thuộc quán được giao, không trả số dư ví (`wallet_balance_vnd = null`, `remaining_vnd = null`, `sufficient = null`). Gate hoặc ví lỗi/quá hạn → `503 UPSTREAM_UNAVAILABLE`, không giả số 0.
  - `upcoming`/`upcoming_payments`: hóa đơn `approved`/`scheduled` sẽ bị trừ tiền ở ngày tới, sớm nhất trước, có `scheduled_for` và `by_mandate` (quy tắc tự chi duyệt, không ai bấm). Tự chi không bao giờ im lặng: thẻ Hôm nay, thẻ lô và câu trả lời của Kế toán trưởng đều nói khoản nào, ngày nào trừ tiền, và chủ chuỗi hủy được trước ngày chi.
- `ProposedAction.kind` bổ sung `open_blocked_list` (O, A; `target_ids = []`; nhãn `"Mở danh sách bị chặn"`). Với `preview_bulk_approval` (chỉ O), core luôn tự dựng danh sách `target_ids` theo đúng quy tắc `POST /m/approval-batches:preview` (P2), tái sử dụng danh sách đã tính từ `daily_digest` trong cùng job/attempt (không gọi lại Gate dưới lease) và thay thế hoàn toàn tập con hoặc ID do model đề xuất (bỏ nút nếu rỗng); UI mở duyệt hàng loạt theo đúng khóa tập ID này và kiểm lại qua `POST /m/approval-batches:preview`.

T13 (hiển thị): tên hàng chứa số được kiểm nguyên văn cả tên theo trích dẫn nguồn trusted; giữ nguyên tên/quy cách/đơn vị trong đoạn đó. Số liệu ở ngoài tên vẫn cần bằng chứng riêng. Tờ trình và kết luận Thủ quỹ trên merchant dùng hồ sơ duyệt còn hiệu lực/đã sử dụng để viết câu đã tự duyệt theo quy tắc hoặc Chủ chuỗi đã duyệt; nội dung lưu gốc và projection nội bộ không đổi. Nhãn trường XML đã biết dùng tiếng Việt, trường chưa biết hiển thị giá trị nguyên văn dưới nhãn “Thông tin khác”.

T13b: Khi đã có duyệt theo quy tắc hoặc hóa đơn đã duyệt/đã chi, câu trạng thái do code dựng từ hồ sơ duyệt/trạng thái hóa đơn; bỏ câu bot về Chủ chuỗi hoặc chính sách duyệt để không trình bày đề xuất cũ như trạng thái hiện tại. Nội dung bot dịch mọi kiểu viết bot ID theo danh mục, tên trường nội bộ và bỏ mã kịch bản/quy tắc; số thập phân hiển thị kiểu Việt Nam tối đa một chữ số lẻ. Dữ liệu nghiệp vụ gốc không đổi.

T14: Hội thoại gắn tối đa một trong `invoice_id` / `purchase_order_id`. Đơn phải thuộc tenant và, với quản lý quán, thuộc quán được phép xem; sai hoặc gắn cả hai → `400 VALIDATION_FAILED`, field `context.purchase_order_id`. Hội thoại trả lại ngữ cảnh khi tải lại. UI hiện thẻ đơn gọn ở đầu luồng (NCC, quán, tổng tiền, lượng đặt/nhận), bấm mở đơn; nút hỏi về đơn truyền id, không hiện id/SKU.


### T18 — Phân tích lô trong chat (01/12/2026)

`GET /m/conversations/{conversation_id}/analysis`: chủ chuỗi/kế toán, hội thoại riêng. Code dựng `proposal` từ hóa đơn `new` trong tenant (hai vai có phạm vi toàn chuỗi): số lượng, tổng tiền biết được, số thiếu tiền, nguồn. Chỉ đề xuất sau câu hỏi ở kênh điều phối không gắn hóa đơn/PO. Kể cả “phân tích đi” cũng chỉ mở đề xuất, không tạo job.

`POST` cùng route, body `{}`, bắt buộc `Idempotency-Key`: code khóa hóa đơn theo ID, chọn lại `new`, chuyển `investigating`, gọi hàng đợi cũ và phát `invoice.status_changed` trong cùng giao dịch. Không nhận danh sách từ client/LLM. Lô rỗng/hội thoại lưu trữ/sai kênh → `409 INVALID_STATE`; quản lý quán → `403 ROLE_NOT_ALLOWED`; hội thoại người khác → `404 NOT_FOUND`. Retry cùng khóa trả cùng lô.

Thành viên lô (batch_id, thời điểm, cặp invoice/job) lưu tại JSON `core.conversations.analysis_batches`; reset hội thoại xóa lô. Không thêm dữ liệu vào subject/session agent. Kết quả đọc từ jobs/invoices hiện tại.

`GET .../analysis/events`: một SSE cho cả hội thoại, dùng tiến trình job hiện có (`bot_states`); phát `analysis.snapshot` khi job/hóa đơn đổi. Reconnect gửi đầy đủ snapshot, không cần replay cursor; timeout/keepalive/poll interval lấy từ cấu hình SSE. Tiếp tục theo dõi thanh toán sau khi điều tra xong. UI không mở stream/poll từng dòng.

Thẻ lô nhóm theo màu. Chỉ ghi đã tự chi khi `paid` và phê duyệt `mandate`; lịch chi chưa đến hạn không phải đã chi. Lý do bằng code. Một hành động chính/dòng mở luồng khung hóa đơn hiện có; chỉ chủ chuỗi được duyệt. Duyệt lô mở preview cũ, preview/Gate kiểm lại phần hợp lệ.

`AnalysisRow.reason_labels` là mảng nhãn tiếng Việt do core dựng từ mã lý do, bỏ `OK`, khử trùng mã, sắp giảm dần theo mức sàn nghiêm trọng (đỏ trước vàng); cùng mức giữ thứ tự nguồn, mã chưa biết dùng nhãn trung tính và mức vàng. Giữ nguyên `reason` để tương thích. Thẻ chat hiện tối đa 3 nhãn dạng gạch đầu dòng, thêm “và N lý do khác” khi còn, rồi câu có sẵn “Mở hóa đơn để xem kết quả kiểm tra.”; thiếu hoặc rỗng nhãn thì hiện `reason` như cũ. Pane chi tiết hiện chỉ liệt kê hóa đơn, không có chuỗi lý do.

T18: `bulk_candidate_invoice_ids` do server chọn bằng bulk_exclusion hiện có (mandate, mã lý do, xác minh, escrow và job hoàn tất); UI chỉ chuyển danh sách này vào preview hiện có để Gate kiểm lại.

### T19 — đường xử lý hóa đơn đỏ (01/12/2026)

Mọi lý do có đúng cách gỡ ở §6b; lý do ngoài danh mục không được suy thành cho phép chi: giải thích kiểm tra chưa hoàn tất, cho điều tra lại hoặc từ chối. Mỗi cách gỡ có câu giải thích nghiệp vụ; không hiện mã nội bộ. NCC chưa có được thêm từ trường tên/MST đã phân tích của hóa đơn bằng POST /m/vendors, tuyệt đối không sao chép TK cá nhân. Trạng thái cho phép đăng ký/liên kết/điều tra lại: pending_approval, blocked, approved, scheduled, payment_failed; thay approval/lịch chi như reinvestigate.

Khi cọc chưa có PO: chủ chuỗi chọn PO đang mở cùng NCC/quán hoặc tạo PO theo giá hợp đồng có hiệu lực qua API hiện có. Chưa có hợp đồng thì phải thỏa thuận hợp đồng trước, không dùng giá trên hóa đơn làm giá hợp đồng. PO được chọn cho tạo cọc trước; chỉ gọi link-purchase-order khi cọc held, giữ kiểm tra cùng quán và tổng hóa đơn bằng cọc. Đăng ký NCC sẽ điều tra lại, phải chờ kết quả blocked mới tạo cọc theo quy tắc hiện có. Tài khoản công ty escrow_only vẫn qua F12 và xác thực mạnh.

T19 hiển thị: trạng thái `new` ghi “Chưa phân tích” trên thẻ, digest và bảng trả lời. Nhóm pending gồm cả new/investigating ghi “Chưa có kết quả phân tích” khi trộn hai trạng thái, không giả tất cả đang chạy. Kết luận Thủ quỹ bỏ câu Gate thiếu phê duyệt đã lỗi thời khi đã có hồ sơ duyệt thực tế; giữ nguyên cảnh báo rủi ro và payload nội bộ.

T19 xử lý thứ tự sự kiện: `:link-purchase-order` cũng nhận hóa đơn `escrow_held` chưa gắn đơn và chưa có approval active trên hóa đơn, nhưng chỉ khi approval của đúng cọc held ghi `source_invoice_id` là hóa đơn này. Giữ nguyên mọi kiểm tra cùng NCC/quán/tổng tiền; hóa đơn giữ cọc khác không được gắn. Ngoại lệ không áp dụng cho `:unlink-purchase-order`.


T15: Trích dẫn merchant bổ sung `source: {label, open?: {kind: invoice|purchase_order|vendor|stats|payments|cashflow, id?}}`, code dựng từ tool_call đã lưu cùng tenant/job/attempt; record kiểm lại tenant/quán trước khi trả liên kết. Nguồn không mở được hiện nhãn tiếng Việt. Không lưu source vào lịch sử nội bộ/AnswerSubmission. Nhấp số mở pane hoặc nguồn ngắn; bỏ hộp “Giá trị có nguồn”.
Mỗi giá trị trích dẫn tìm trong output (mọi tool, kể cả tool bot dùng) đúng một dòng tin cậy có `invoice_id`/`purchase_order_id` mang chính giá trị đó; nếu thấy thì giá trị mở chứng từ ấy. Các giá trị trong cùng trích dẫn mà mở chứng từ khác nhau được tách thành nhiều trích dẫn cùng `tool_call_id`, nên mỗi số hóa đơn trong câu trả lời mở đúng hóa đơn ở pane bên.

### Phase 2 E1 — Lưu trữ và quản trị memory theo bot (02/12/2026)

Các endpoint dưới đây chỉ mở khi cờ cấu hình `MEMORY_ENABLED=true` (mặc định `false`; khi tắt mọi đường dẫn trả `404 NOT_FOUND` và `GET /m/me` không cấp quyền `bot_memories:*`). Khi bật, `GET /m/me` bổ sung `bot_memories:read`, `bot_memories:write`, `bot_memories:approve` cho `owner`, và `bot_memories:read`, `bot_memories:propose` cho `accountant`; `store_manager` không vào màn quản trị (`403 ROLE_NOT_ALLOWED`).

| Method | Path | Vai | Header bắt buộc | Body → Kết quả |
|---|---|---|---|---|
| GET | `/m/bots/{bot_id}/memories` | O A | — | Lọc `status` (`active \| expired \| superseded \| revoked`), `subject_type` (`vendor \| store`), `subject_id`, `limit` (1..200, mặc định 50), `cursor` → `BotMemoryListResponse {items: [BotMemory], next_cursor}` |
| GET | `/m/bots/{bot_id}/memories/{memory_id}` | O A | — | `BotMemoryDetail` (kèm `revisions: [BotMemoryRevision]`, header `ETag`) |
| POST | `/m/bots/{bot_id}/memories` | O | `Idempotency-Key` | `{subject_type, subject_id, content, ttl_days?, supersedes_memory_id?}` → `201 BotMemory` (`ETag`). Tạo ghi chú `active` trực tiếp (`source_kind = merchant_note`, `provenance = trusted`). Nếu có `supersedes_memory_id`, ghi chú cũ cùng tenant/bot/subject chuyển `superseded` trong cùng giao dịch |
| PATCH | `/m/bots/{bot_id}/memories/{memory_id}` | O | `Idempotency-Key`, `If-Match` | `{content, ttl_days?, note?}` → `200 BotMemoryDetail` (`ETag`). Chỉ sửa ghi chú đang `active` và chưa hết hạn; tăng `version`, lưu lịch sử vào `core.bot_memory_revisions` và `core.audit_events` |
| POST | `/m/bots/{bot_id}/memories/{memory_id}:revoke` | O | `Idempotency-Key`, `If-Match` | `{reason?}` → `200 BotMemory` (`ETag`). Thu hồi mềm (`status = revoked`), không xóa cứng |
| GET | `/m/bots/{bot_id}/memory-proposals` | O A | — | Lọc `status` (`pending \| approved \| rejected \| expired`), `subject_type`, `subject_id`, `limit` (1..200), `cursor` → `MemoryProposalListResponse {items: [MemoryProposal], next_cursor}` |
| POST | `/m/bots/{bot_id}/memory-proposals` | O A | `Idempotency-Key` | `{subject_type, subject_id, content, ttl_days?, supersedes_memory_id?}` → `201 MemoryProposal` (`status = pending`, `source_kind = merchant_proposal`, `provenance = trusted`, hạn chờ theo `MEMORY_PROPOSAL_TTL_DAYS`, header `ETag`) |
| POST | `/m/bots/{bot_id}/memory-proposals/{proposal_id}:approve` | O | `Idempotency-Key`, `If-Match` | `{ttl_days?, note?}` → `200 {proposal: MemoryProposal, memory: BotMemory}` (`ETag`). Khóa dòng đề xuất, kiểm nguyên tử `status = pending` và chưa quá hạn, tạo đúng một `core.bot_memories` (ràng buộc duy nhất theo `source_proposal_id`) trong cùng giao dịch |
| POST | `/m/bots/{bot_id}/memory-proposals/{proposal_id}:reject` | O | `Idempotency-Key`, `If-Match` | `{note?}` → `200 {proposal: MemoryProposal, memory: null}` (`ETag`). Chỉ từ chối đề xuất `pending` còn hạn |

Quy tắc chung:
- **Tiền tố ID**: `mem_` (`memory_id`), `mpr_` (`proposal_id`), `mrv_` (`revision_id`).
- **Phạm vi và RLS**: `bot_id` phải thuộc `control.bot_definitions` của hệ thống hoặc đúng tenant (bot `archived` chỉ cho đọc và thu hồi, từ chối tạo mới/duyệt bằng `409 INVALID_STATE`). `subject_id` phải là `vendor_id` hoặc `store_id` thuộc đúng tenant (ngoài tenant → `404 NOT_FOUND`). Mọi bảng `core.bot_memories`, `core.bot_memory_revisions`, `core.memory_proposals` bật `ENABLE/FORCE ROW LEVEL SECURITY` theo `app.tenant_id`.
- **Giới hạn cấu hình**: `MEMORY_DEFAULT_TTL_DAYS` (180), `MEMORY_MAX_TTL_DAYS` (365), `MEMORY_PROPOSAL_TTL_DAYS` (30), `MEMORY_MAX_CONTENT_CHARS` (500), `MEMORY_LIST_DEFAULT_LIMIT` (50), `MEMORY_LIST_MAX_LIMIT` (200). `expires_at` tính bằng `Clock` phía server.
- **Tương tranh và chống trùng**: kiểm replay `Idempotency-Key` trước khi kiểm `If-Match` (`ETag` dạng `"<id>:v<version>"`, thiếu/sai → `412 PRECONDITION_FAILED`); cùng `Idempotency-Key` khác payload → `409 IDEMPOTENCY_KEY_REUSED`. Chặn trùng nội dung chuẩn hóa đang `active` hoặc `pending` trên cùng `(tenant_id, bot_id, subject_type, subject_id)` bằng `409 INVALID_STATE`.
- **Điểm xác thực mạnh còn chờ chốt**: E1 dùng xác thực phiên merchant hiện hành (`Authorization: Bearer <session_jwt>`) kết hợp guard vai trò phía server, **không** thay đổi cơ chế `step-up` / duyệt chi của Payment Gate. Yêu cầu xác thực mạnh (`auth_proof`) khi tạo/sửa/duyệt/thu hồi memory là điểm mở trong spec Phase 2 (§5 *Quyết định cần chủ dự án chốt*) cần chốt trước khi bật `MEMORY_ENABLED=true` trên production.
- **Audit**: mọi thao tác tạo, sửa, thay thế, thu hồi memory và tạo, duyệt, từ chối đề xuất ghi bản ghi chỉ-thêm vào `core.audit_events` trong cùng giao dịch (`bot_memory.created`, `bot_memory.edited`, `bot_memory.superseded`, `bot_memory.revoked`, `memory_proposal.created`, `memory_proposal.approved`, `memory_proposal.rejected`).
