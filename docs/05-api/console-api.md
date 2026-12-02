# Console API (`/console/*`, cổng 8002)

Trạng thái: **v0.5 (02/12/2026)**, cập nhật A2 Phase 2: bổ sung truy vết vận hành agent chỉ đọc (`GET /console/jobs`, `GET /console/jobs/{job_id}/trace`, vai `platform_admin` / `risk_lead`, metadata allowlist, `tenant_ref` dùng HMAC khóa `TENANT_REF_HMAC_SECRET`, đường đọc hẹp cho login role `console_api` có kiểm staff role trong DB, nhật ký đọc vận hành `risk.trace_access_log` có retention theo config). File OpenAPI: `contracts/openapi/core-console.yaml` (phạm vi C1–C3 + A2 truy vết chỉ đọc). Các phần quản trị grant/bot/model khác ở §6 và Sự cố agent (§7) vẫn ở **lộ trình**. Chỉ mở trong mạng nội bộ MoMo.

Mọi endpoint cần `Authorization: Bearer <staff_jwt>`. Vai nhân viên (`staff_roles`): **RA** = `risk_analyst`, **RL** = `risk_lead`, **CS** = `support_agent`, **PA** = `platform_admin`. Console **không có endpoint nào đọc danh sách hóa đơn của tenant**; chỉ tra bằng chứng theo ticket (§5).

Maker-checker: hành động có cột "Checker" cần người thứ hai có vai RL và `checker ≠ maker`; vi phạm → `409 MAKER_CHECKER_VIOLATION`.

## 1. Phiên

| Method | Path | Vai | Kết quả |
|---|---|---|---|
| POST | `/console/auth/session` | — | `{sso_token}` → `{staff_jwt, expires_at, staff: {staff_id, name, roles}}` (demo: token từ `POST /sim/identity/staff-tokens`) |
| GET | `/console/me` | mọi vai | thông tin nhân viên |

## 2. Cảnh báo và case (v1)

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| GET | `/console/alerts` | RA RL | lọc `status`, `source`, `reason_code`, `created_from` → trang `Alert`, sắp theo thời gian (v1) |
| GET | `/console/alerts/{alert_id}` | RA RL | `Alert` + `indicators: [Indicator]` + `occurrences: [{tenant_ref, at, reason_codes}]` (`tenant_ref` là mã ẩn danh, không phải tên cửa hàng) |
| POST | `/console/alerts/{alert_id}:assign` | RA RL | `{assignee_staff_id}` |
| POST | `/console/alerts/{alert_id}:dismiss` | RA RL | `{note}` |
| POST | `/console/cases` | RA RL | `{alert_ids, summary}` → `201 Case` |
| GET | `/console/cases` | RA RL | lọc `status` |
| GET | `/console/cases/{case_id}` | RA RL | `Case` + `actions: [CaseAction]` |
| POST | `/console/cases/{case_id}/actions` | RA RL | `{type: note \| propose_hard_block \| propose_cross_alert_withdrawal, payload}` → `201 CaseAction (proposed; note = applied ngay)` |
| POST | `/console/case-actions/{action_id}:approve` | RL (Checker) | → `CaseAction (applied)` |
| POST | `/console/case-actions/{action_id}:reject` | RL (Checker) | `{note}` |
| POST | `/console/case-actions/{action_id}:withdraw` | Maker (RA RL) | `{note?}` → `CaseAction (withdrawn)` (người đề xuất tự rút đề xuất đang chờ duyệt) |
| POST | `/console/cases/{case_id}:close` | RA RL | `{note}` |

`propose_hard_block` (`payload {indicator_ids, list_ref}`) chỉ hợp lệ khi indicator có trong danh sách chính thức (core tra `GET /sim/simo/indicators:check`); không có → `422 VALIDATION_FAILED code=NOT_ON_OFFICIAL_LIST` (D6). Áp dụng → ghi `risk.hard_blocks` (Gate đọc) và phát `hard_block.applied`.

## 3. Cảnh báo chéo (F3)

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| POST | `/console/cross-alerts` | RA RL (1 người) | `{alert_id, indicator_ids, reason_codes, note}` → `201 CrossAlert (published)`. Phát `cross_alert.published` |
| GET | `/console/cross-alerts` | RA RL | lọc `status` |
| GET | `/console/cross-alerts/{cross_alert_id}` | RA RL | `CrossAlert` + `affected_invoice_count` (số lượng, không có id hóa đơn) |

Gỡ cảnh báo chéo (nới lỏng) đi qua case action `propose_cross_alert_withdrawal` + Checker; khi áp dụng phát `cross_alert.withdrawn`.

## 4. Kill switch (F4)

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| POST | `/console/kill-switches` | RA RL (1 người) | `{scope: KillSwitchScope, target_id, reason}` → `201 KillSwitch (engaged)`. Có hiệu lực ngay: Gate đọc ở mỗi lần đánh giá; core không cấp token cho bot/tool bị tắt ở phiên mới và chặn ở mỗi lần gọi tool |
| GET | `/console/kill-switches` | mọi vai | lọc `status`, `scope` |
| POST | `/console/kill-switches/{kill_switch_id}/release-requests` | RA RL (Maker) | `{reason}` → `201 KillSwitchReleaseRequest (proposed)` |
| POST | `/console/kill-switch-release-requests/{request_id}:approve` | RL (Checker) | → `KillSwitch (released)`, phát `kill_switch.released` |
| POST | `/console/kill-switch-release-requests/{request_id}:reject` | RL (Checker) | `{note}` |

`target_id`: `indicator_id` · `tenant_id` · `bot_id` · `tool_id` · `null` khi `auto_pay_global`.

## 5. Tra bằng chứng cho CSKH (F6)

Mọi endpoint ở đây bắt buộc header `X-Ticket-Id` theo định dạng `^CS-\d{8}-\d{4}$`; thiếu hoặc sai định dạng → `403 TICKET_REQUIRED`. v1 không nối hệ thống CSKH: kiểm định dạng mã ticket và ghi **đúng một** dòng `access_log` (ai, ticket hợp lệ, loại tài nguyên, kết quả cuối cùng `ok | refused | not_found | ambiguous | error`, lúc nào) cho mỗi request, kể cả khi lỗi 4xx hoặc lỗi Gate. Ranh giới DB: quyền `EXECUTE` trên hai hàm `SECURITY DEFINER` tra bằng chứng chỉ cấp riêng cho login role `console_api` (không cấp cho role `staff`); `console-api` chỉ truyền `staff_id` sau khi xác thực JWT và hàm trong DB kiểm tra `staff_id` tồn tại trong `control.staff_users` kèm vai `support_agent` hoặc `risk_lead`. Hàm DB chỉ trả các trường có kiểu cố định trong allowlist (không trả chữ tự do của bot hay byte gốc chứng từ). MST người bán chỉ hiện khi trùng MST của NCC trong danh bạ tenant; ngược lại hiện `không xác minh được` (trường MST trong XML có thể chứa bất cứ gì, ví dụ SĐT). Bản che của chứng từ không có tài khoản nhận: một chứng từ có thể thuộc nhiều chuỗi lệnh chi cùng ticket, tài khoản nhận chỉ xem trong `EvidenceChain`. `access_log.resource_id` chỉ lưu mã đã tra ra chuỗi bằng chứng; mã chưa tra ra lưu dạng `<loại>:hmac_<16 hex>` (HMAC khóa `TENANT_REF_HMAC_SECRET`), sai định dạng lưu `invalid_ref`.

| Method | Path | Vai | Kết quả |
|---|---|---|---|
| GET | `/console/evidence` | CS RL | đúng **một** trong: `?payment_intent_id=`, `?rail_txn_id=`, `?invoice_ref=<MST bán>:<ký hiệu>:<số>` → `EvidenceChain` (PII che) |
| GET | `/console/evidence/documents/{document_id}` | CS RL | bản **đã che** của file gốc (số TK, SĐT, CCCD, email thay bằng `***`) kèm `sha256` của bản gốc để đối chiếu. Chỉ khi `document_id` nằm trong một `EvidenceChain` đã tra với cùng ticket trong 1 giờ. Xem bản không che: lộ trình (break-glass) |
| GET | `/console/access-log` | RL PA | lọc `staff_id`, `ticket_id`, `from`, `to` |

## 6. Nền tảng (GET chỉ đọc cho demo)

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| GET | `/console/tenants` | PA RL | trang `{tenant_id, name, created_at, mandate_mode}` |
| GET | `/console/tenants/{tenant_id}/stores` | PA RL | `[{store_id, name, address}]`; tenant không tồn tại → 404 |
| GET | `/console/tools` | PA | `[ToolDefinition]` + `granted_tenant_count` |
| GET | `/console/tool-grants` | PA | Trang quyền `active` hoặc `revoked` có `version` và `required_bot_ids`, lọc `tenant_id`, `tool_id` |
| POST | `/console/tool-grants` | PA | `{tenant_id, tool_id}` → `201`. Cấp lại cập nhật đúng grant và tạo phiên bản hiệu lực mới. |
| POST | `/console/tool-grants/{grant_id}:revoke` | PA | `{reason, confirm_required_prefetch?}` → grant `revoked`. Công cụ bắt buộc của bot hệ thống yêu cầu xác nhận. Bot tenant dùng công cụ bị chuyển sang `disabled` trong cùng giao dịch. |
| GET | `/console/audit-log` | PA RL | Trang sự kiện thay đổi quyền công cụ và trạng thái bot liên quan, lọc `tenant_id`, `tool_id`. |
| GET | `/console/bots` | PA | bot hệ thống + thống kê bot tenant theo template |
| GET | `/console/bots/{bot_id}/metrics` | PA | `{window_days, jobs, findings_by_severity, timeout_rate, invalid_output_rate, false_alarm_rate \| null}` |
| GET | `/console/model-configs` | PA | `[{purpose: bot \| brief, primary_model, fallback_model, max_tokens, timeout_s}]` |
| PATCH *(lộ trình)* | `/console/model-configs/{purpose}` | PA | merge patch, `If-Match` bắt buộc |
| GET | `/console/policies` | mọi vai | `PlatformLimits` + kill switch đang bật |
| GET | `/console/jobs` *(A2 — đã triển khai)* | PA RL | phân trang (`cursor`, `limit`), lọc `from`, `to`, `task_type`, `status`, `bot_id`, `tenant_ref` (HMAC `tref_<16 hex>`). Chỉ trả metadata allowlist vận hành (không `tenant_id`, không ID hóa đơn/hội thoại, không payload/PII) |
| GET | `/console/jobs/{job_id}/trace` *(A2 — đã triển khai)* | PA RL | `{job_id, trace_id, task_type, status, tenant_ref, current_attempt, has_missing_logs, legacy_data, spans, tool_calls, attempts[]}` (phân trang timeline theo attempt qua `?attempt=&timeline_limit=&timeline_offset=`). Mỗi attempt có `spans`, `tool_calls` (join metadata từ `core.tool_calls`, không payload), `denied_tool_calls` (tách riêng từ chối core gateway và `runtime_local`), `bots` (`bot_version`, `prompt_hash`, `skills_used`, `model`), `has_missing_logs` và `missing_reasons`. Tool ngoài registry dùng mã cố định `__unknown_tool__` |

Ranh giới DB cho truy vết A2: quyền `EXECUTE` trên `risk.list_console_jobs` và `risk.get_console_job_trace` (`SECURITY DEFINER`, owner `migrator`, `search_path = pg_catalog, core, risk, control, pg_temp`) chỉ cấp cho login role `console_api` (không cấp cho `staff`); hàm tự kiểm `staff_id` tồn tại trong `control.staff_users` kèm vai `platform_admin` hoặc `risk_lead` và chỉ trả trường allowlist. Mỗi lượt gọi ghi 1 dòng vào nhật ký đọc vận hành `risk.trace_access_log` (tách khỏi `risk.access_log` dành riêng cho bằng chứng có ticket CSKH); metadata trace và audit đọc có retention theo config (`TRACE_METADATA_RETENTION_DAYS`, `TRACE_READ_AUDIT_RETENTION_DAYS`) và dọn theo lô.

Console vẫn **không đọc hóa đơn tenant**. Ghi chỉ có cấp/thu quyền công cụ (Phase 2); sửa model và rollback bot vẫn là lộ trình.

- `core.stores` không có cột `status`, nên không trả hoặc suy đoán trạng thái cửa hàng. Tool không có cột `name`: dùng `description` làm tên đọc được.
- Tenant phân trang `{items, next_cursor}` bằng `cursor`, `limit` (mặc định 50, tối đa 200), thứ tự `created_at DESC, tenant_id DESC` như alerts; `mandate_mode` lấy mandate có version lớn nhất, chưa có → `null`.
- Tool trả đúng `ToolDefinition` và `granted_tenant_count`. Grant dùng hợp đồng Phase 2: trang `{grant_id, tenant_id, tool_id, status, version, created_at, required_bot_ids}`, lọc `tenant_id`, `tool_id` (gộp 02/12: trang Nền tảng đọc chung endpoint này, tên chuỗi lấy từ `/console/tenants`).
- Bot trả `[{bot_id, name, enabled, archived, active_version, tenant_bot_count}]`: bot hệ thống, tên từ manifest bản active (thiếu tên → `null`), `tenant_bot_count = null` vì DB chưa lưu liên kết template của bot tenant; không suy đoán từ tên hoặc định danh.
- Kế toán trưởng (`chief-accountant`) là điều phối tích hợp trong runtime, không phải một trong sáu bot chuyên môn được seed vào `control.bot_definitions`. Danh mục Console bổ sung điều phối từ cấu hình `control.model_configs` có `purpose = brief`: tên Kế toán trưởng, `enabled = true`, `archived = false`, `active_version = null`, `tenant_bot_count = null`; không có cấu hình này thì không thêm dòng. Đây là trạng thái có cấu hình, không phải đo sức khỏe runtime; không thêm bot vào phiên agent hay đổi seed chuyên môn. UI ghi “Điều phối tích hợp” cho phiên bản của điều phối. Chất lượng vẫn chỉ đếm finding thực mang `bot_id = chief-accountant` trong cửa sổ, không suy đoán từ tổng job hay tờ trình; không có finding thì đếm 0, tỷ lệ chưa đủ dữ liệu.
- Metrics nhận `window_days` tùy chọn (số ngày dương; mặc định cấu hình `CONSOLE_METRICS_WINDOW_DAYS=30`). Khung `[now - window_days, now]` theo đồng hồ nghiệp vụ. `jobs` đếm job phân biệt có finding của bot; `findings_by_severity` đếm finding theo màu, chỉ attempt hiện tại, không superseded. Không đủ dữ liệu gắn lỗi với bot và không có nhãn báo nhầm đã xác minh: `timeout_rate`, `invalid_output_rate`, `false_alarm_rate` trả `null`.
- Policies trả `{platform_limits: PlatformLimits, kill_switches: [{policy_id, scope, status, engaged_at}]}` đang engaged; thiếu trần → 503, không thay bằng 0. Không trả target, lý do tự do hay cấu hình ngoài allowlist.
- Các GET thông thường như alerts không ghi access log; các GET nền tảng dùng cùng quy ước. Hàm `SECURITY DEFINER` chỉ cấp `EXECUTE` cho login `console_api`, kiểm vai staff và chỉ trả trường allowlist; staff vẫn không đọc trực tiếp bảng tenant, bot, grant hoặc hóa đơn.

Sửa trần nền tảng (`PlatformLimits`) không có trong v1: giá trị nạp từ seed.

## 7. Sự cố agent *(lộ trình — đề xuất v0.3, 27/11/2026)*

Trạng thái: **đề xuất**, chưa có trong `contracts/openapi/core-console.yaml`; demo chạy trên bản giả lập trong `apps/console`. Ngắt khẩn cấp (§4) chỉ là bước **khoanh vùng**. Một sự cố gom cả vòng: phát hiện → khoanh vùng → đo phạm vi ảnh hưởng → khắc phục → kiểm tra lại các quyết định bot đã ra trong khung giờ lỗi → đóng bằng postmortem. Cách làm theo NIST SP 800-61 (contain, eradicate, recover) và runbook vận hành agent; lý do ở [architecture.md §9](../02-architecture/architecture.md).

**Mức độ.** `sev1` tiền có thể đã đi sai hoặc bot bị điều khiển · `sev2` bot hỏng diện rộng nhưng chưa chi sai · `sev3` chất lượng giảm. Mỗi `IncidentKind` có **mức sàn** (seed `incident_kinds`); mở thấp hơn sàn → `422 VALIDATION_FAILED code=SEVERITY_BELOW_FLOOR`. Phân vân thì chọn mức cao hơn.

| Method | Path | Vai | Body → Kết quả |
|---|---|---|---|
| GET | `/console/bot-errors` | RA RL PA | `?hours=24` → `[BotErrorGroup]`: lỗi bot gộp theo `bot_id × tool_id × error`, kèm vài `job_id` mẫu để mở trace (§6) |
| POST | `/console/incidents` | RA RL PA | `{kind, severity, title, bot_ids, tool_ids, window_from}` → `201 Incident (investigating)`, người mở là `commander`. Phát `incident.opened` |
| GET | `/console/incidents` | mọi vai | lọc `status`. CSKH cũng xem để trả lời khách |
| GET | `/console/incidents/{incident_id}` | mọi vai | `Incident` kèm `timeline` |
| POST | `/console/incidents/{incident_id}/notes` | RA RL PA | `{text}` → dòng timeline |
| GET | `/console/incidents/{incident_id}/impact` | RA RL PA | `IncidentImpact`: số lượt điều tra có bot liên quan trong `[window_from, window_to ?? now]`, theo màu, số cửa hàng, số hóa đơn **chưa chi**, số khoản **đã chi** và tổng tiền. Chỉ số đếm, không có id hóa đơn |
| POST | `/console/incidents/{incident_id}:recheck` | RA RL | `{reason}` → `202 IncidentImpact`. Hóa đơn chưa chi trong khung giờ được core điều tra lại như `/m/invoices/{id}:reinvestigate` (approval `superseded`, intent `authorized` hủy với `INVOICE_REINVESTIGATED`). Khoản đã chi: core gửi thông báo cho cửa hàng tự đối soát. Một người làm được vì chỉ siết chặt. Phát `incident.recheck_requested` |
| POST | `/console/bots/{bot_id}:rollback` | PA | `{to_version, reason, incident_id?}` → `Bot`. Chỉ về version từng `active` (đã duyệt); phiên mới chốt version mới (agent-lifecycle-and-memory.md). Phát `bot.status_changed` |
| POST | `/console/incidents/{incident_id}:mitigate` | commander | `{note}` → `mitigated` (đã khoanh vùng, không còn lan) |
| POST | `/console/incidents/{incident_id}:resolve` | commander | `{note}` → `resolved`, chốt `window_to = now` |
| POST | `/console/incidents/{incident_id}/postmortem` | commander | `Postmortem` → lưu. Chỉ khi `resolved` |
| POST | `/console/incidents/{incident_id}:close` | RL (Checker, ≠ commander) | → `closed`. Thiếu postmortem → `409 INVALID_STATE`; còn kill switch `engaged` có `incident_id` này → `409 INVALID_STATE detail=kill_switches_engaged` (không để tool/bot bị tắt mà không ai theo dõi) |

Khoanh vùng dùng lại các nút sẵn có, ghi `incident_id` để timeline tự nối: `POST /console/kill-switches` nhận thêm `incident_id?`; "chế độ an toàn" chính là kill switch `auto_pay_global` (bot vẫn điều tra và đề xuất, không khoản nào tự chi); chuyển mô hình dự phòng là `PATCH /console/model-configs/{purpose}` với `incident_id?` trong body. Timeline tự ghi: mở, ghi chú, đổi trạng thái, kill switch, rollback, đổi mô hình, kiểm tra lại.

Gỡ ngắt khẩn cấp gắn với sự cố vẫn theo maker-checker ở §4. Thu hồi tiền đã chi sai nằm ngoài PayMatch (rail/ngân hàng); console chỉ cho số khoản và tổng tiền để đội xử lý.
