# Kiến trúc PayMatch

Trạng thái: **Đã chốt (v0.3, 26/11/2026)**. Phạm vi v1 ở [problem-definition.md mục 6c](../01-requirements/problem-definition.md). Thay đổi phải cập nhật tài liệu này (mục 9).

Tài liệu liên quan: [problem-definition.md](../01-requirements/problem-definition.md) (đọc trước) · [flows.md](flows.md) (các luồng) · [data-model.md](data-model.md) · [payment-gate.md](payment-gate.md) · [repo-and-testing.md](repo-and-testing.md) (repo, test, scale) · [agent-runtime.md](../03-agents/agent-runtime.md) (thiết kế agent) · [agent-roster.md](../03-agents/agent-roster.md) · [bot-manifest.md](../03-agents/bot-manifest.md)

## 1. Bối cảnh

Chuỗi F&B 15 quán + 1 bếp trung tâm (~45 NCC, ~550 hóa đơn/tháng, ≤ 100 lao động có BHXH; xem [persona.md](../04-data/persona.md)) có 1 chủ chuỗi, 2 kế toán, 15 quản lý quán và 1 quản lý bếp trung tâm, nhưng vẫn phải gánh việc của khoảng 6 vai trong một phòng tài chính. PayMatch là **phòng kế toán ảo**: mỗi agent là một vai nghề thật, mang checklist nghề, tool và giới hạn quyền của vai đó. Phía MoMo có **console** để giám sát rủi ro toàn mạng lưới và quản trị bot.

Một câu: *AI điều tra, tổng hợp và trả lời; người quyết; code chi tiền.*

## 2. Bốn mặt phẳng (logic)

| Mặt phẳng | Chủ | Nội dung |
|---|---|---|
| **Merchant plane** (data plane) | Từng cửa hàng (tenant) | Hóa đơn, 6 bot + Kế toán trưởng điều phối, Finding, thẻ duyệt, mandate, hỏi đáp |
| **Risk intelligence plane** | MoMo | Indicator (TK băm, MST, SĐT, thẻ, merchant), hàng chờ cảnh báo, case, cảnh báo chéo, tra SIMO giả lập. Lộ trình: gom cụm, điểm rủi ro, đồ thị thực thể, báo cáo SIMO |
| **Control plane** | MoMo | Tenant, tool registry, duyệt template bot, policy & kill switch, cấu hình model, RBAC nhân viên |
| **Payment plane** | Payment Gate | Kiểm mandate/policy, token một lần, ledger |

Merchant plane chỉ gửi **indicator** sang risk plane (qua outbox), **không gửi nội dung hóa đơn**. Cửa hàng khác chỉ thấy "TK này bị gắn cờ trên mạng lưới MoMo", không thấy cửa hàng nào gắn.

### Đầu vào: hóa đơn điện tử

Đầu vào chính của hệ thống là **hóa đơn**. Mọi job đều bắt đầu từ một hóa đơn; các nguồn khác (hợp đồng, đơn hàng, phiếu nhập, tin nhắn, tra cứu thuế…) chỉ là ngữ cảnh để bot điều tra.

| Kênh vào (BR-01, BR-14, BR-15) | Định dạng | Ghi chú |
|---|---|---|
| Email nhận hóa đơn riêng của chuỗi | XML hóa đơn điện tử đính kèm (+ PDF bản thể hiện) | Thân email là nội dung **untrusted** đi kèm, gắn vào hóa đơn |
| Tải lên | XML | |
| Dịch vụ thanh toán hóa đơn của MoMo | Hóa đơn điện, nước | `invoice_type = utility` |
| Ảnh / PDF không có XML | Trích bằng model đọc tài liệu | **Luôn tối thiểu vàng** (`NON_XML_SOURCE`) |
| Cổng HĐĐT của cơ quan thuế | XML | Lộ trình (BR-15) |

Module **`ingest`** (code xác định, không phải agent):
1. Lưu **file gốc bất biến** (hash SHA-256) — mọi bằng chứng trỏ về đây.
2. Parse XML theo định dạng HĐĐT (người bán: tên, MST, TK nếu có; ký hiệu, số, ngày; dòng hàng: tên, đơn vị, số lượng, đơn giá, thành tiền, thuế suất; tổng tiền). Định dạng cụ thể đối chiếu với file XML mẫu thật trước khi code.
3. Kiểm tra bằng code: **idempotency theo `(tenant_id, sha256)` chạy trước** — nếu đúng cùng file đã nạp cho tenant rồi (ví dụ `core-worker` poll lại hộp thư kiểu at-least-once) thì là no-op trả về hóa đơn đã có, không tạo hóa đơn trùng hay `DUPLICATE_INVOICE`; kế đến kiểm tổng các dòng = tổng tiền ([einvoice-xml.md §4](../04-data/einvoice-xml.md#4-ánh-xạ-sang-paymatch-và-quy-tắc-kiểm-tra-ingest)); chống trùng theo `(MST người bán, ký hiệu, int(số))` cho **file khác (`sha256` khác)** (`email`/`bill_pay`: lưu kèm `duplicate_of` + Finding đỏ `DUPLICATE_INVOICE`; `upload`: trả `409 DUPLICATE_INVOICE` kèm `existing_invoice_id`, không lưu); kiểm người bán có trong vendor registry chưa. Lỗi giữ lại → Finding hệ thống `bot_id = ingest` (`AMOUNT_MISMATCH`, `DUPLICATE_INVOICE`, `UNKNOWN_VENDOR`).
4. Lưu `invoices` + `invoice_lines` đã chuẩn hóa, phân loại `invoice_type`, tạo job.

Nhãn nguồn: **số** do code parse từ XML được dùng để tính tiền; **chữ** do người bán viết (tên hàng, ghi chú, thân email) luôn là `untrusted` — đây là chỗ câu lệnh giấu có thể nằm. Số TK trên hóa đơn (nếu có) **chỉ dùng để so** với vendor registry, không bao giờ để trả tiền.

Việc của AI với hóa đơn không phải OCR: bot `procurement` khớp tên hàng ghi tự do với mặt hàng trong hợp đồng và tách quy cách; code tính đơn giá/cái; các bot khác điều tra người nhận, thuế, chứng từ quanh hóa đơn đó.

## 3. Service và tiến trình (vật lý)

Kiểu **service-based architecture**: vài service thô theo miền, một Postgres chia schema, mỗi schema đúng **một** service được ghi.

| Image | Tiến trình | Mở ra | Auth | Quyền DB |
|---|---|---|---|---|
| `core` | `merchant-api` (`/m/*`) | Public | MoMo Doanh Nghiệp | role `merchant`: ghi `core` và bot tenant trong `control` (`bot_definitions`, `bot_versions`, `skills`), **RLS bắt buộc theo tenant** |
| `core` | `console-api` (`/console/*`) | **Chỉ mạng nội bộ** | SSO nhân viên + RBAC | role `staff`: đọc/ghi `risk`, `control`; **không đọc thẳng bảng hóa đơn** (chỉ qua endpoint tra bằng chứng có mã ticket, ghi log) |
| `core` | `internal-api` (`/internal/*`) | Chỉ mạng service | mTLS/khóa service + **capability token** theo job | role `merchant` (RLS) |
| `core` | `core-worker` | — | — | outbox, tạo alert, đánh giá lại khi có cảnh báo chéo (F3), chạy lịch chi (`scheduled_for`), read model console |
| `agent-runtime` | `agent-worker` (scale ngang) | Không mở cổng | gọi `internal-api` | **Không có credential DB** |
| `payment-gate` | `gate` | Chỉ mạng service | khóa service | ghi `ledger` (chỉ mình nó); đọc `core`, `control`, `risk` |
| `sim-world` | `sim-world` (chỉ demo/test) | Chỉ mạng service | khóa service | **Không dùng Postgres**; dữ liệu JSON nạp vào bộ nhớ, reset = nạp lại |

`sim-world` giả lập **thế giới bên ngoài**: hạ tầng thanh toán (`/rails`: chuyển tiền, thẻ ảo, cọc tạm giữ), **hộp thư nhận hóa đơn (email + XML HĐĐT)**, dịch vụ thanh toán hóa đơn điện nước, SIMO, cổng HĐĐT, tra cứu MST, Zalo, doanh thu MoMo, và `/scenario` để điều khiển demo (đẩy hóa đơn, kẻ gian quẹt thẻ, reset). Gate chỉ **ra lệnh** qua port `PaymentRail`; sim-world mới **giữ và chuyển tiền**. Triển khai thật: thay adapter bằng MoMo/ngân hàng/thuế thật, bỏ sim-world.

Ghi chú: `merchant-api`, `console-api`, `internal-api` là cùng một codebase, khác router được mount. Ngay từ v1 chạy thành **ba container cùng image**, mỗi cái một cổng và một tiền tố (8001 `/m`, 8002 `/console`, 8003 `/internal`), để console và internal không bao giờ lộ chung cổng với merchant. Cổng và hợp đồng API: [05-api/README.md](../05-api/README.md).

```
            web merchant            web console (nội bộ)
                 │                         │
           merchant-api              console-api
                 └──────── core (modules: ingest · merchant · risk · control · tools) ────────┐
                              │  internal-api                                         │
       claim job / tools / Finding (capability token)                         Postgres
                              │                                         schema core · risk · control
                        agent-runtime ──► LLM provider (+ dự phòng, + replay)      schema ledger
                                                                                     ▲
  chủ chuỗi Duyệt ──► core ──► payment-gate (/intents, :execute) ───────────────────┘
                                      │ PaymentRail                tools ──► ToolProvider
                                      ▼                                      ▼
                                   sim-world  (/rails · /simo · /einvoice · /inbox · /chat · /scenario)
```

## 4. Bên trong mỗi service: hexagonal

```
domain/        thuần Python, không I/O: quy tắc Gate, gộp Finding, state machine, tính tiền
application/   use case: nhận hóa đơn, chạy job, duyệt, chi, mở case, gắn cảnh báo chéo
ports/         interface: Repo, ToolProvider, LLM, Clock, SIMO, Ledger
adapters/      http (FastAPI), postgres, llm (theo provider, chưa chốt + replay), sim-world, simo-fake
```

Domain không import adapter. Mọi test nghiệp vụ chạy trên domain + adapter giả, không cần DB hay LLM.

## 5. Ranh giới tin cậy (bất biến — mỗi điều có test, xem repo-and-testing.md)

1. **Bot là ranh giới quyền.** Bot chỉ gọi tool có trong capability token của job; ngoài danh sách → 403. Toàn bộ tool chỉ-đọc.
2. **Không agent nào chi tiền.** agent-runtime không có credential DB, không gọi được Gate. Chỉ core gọi Gate sau khi có duyệt hoặc mandate tự chi.
3. **Tài khoản nhận tiền chỉ lấy từ danh bạ NCC đã xác minh** — Gate tự đọc lại, không nhận số TK từ request.
4. **Bot không nói chuyện trực tiếp với nhau.** Chỉ nộp Finding cho core.
5. **Gộp đơn điệu bằng code:** mức cuối = mức nặng nhất. LLM không quyết màu.
6. **Kế toán trưởng (LLM) không đọc nội dung không đáng tin:** chỉ đọc trường có cấu trúc của Finding (`severity`, `reason_codes`, `evidence`), không đọc `reason` tự do.
7. **Mọi con số tiền do code tính** từ dữ liệu gốc.
8. **Memory chỉ là gợi ý**, chỉ được tăng mức nghi ngờ.
9. **Lỗi = vàng, không bao giờ xanh:** bot lỗi, quá thời gian, output sai schema, thiếu bot bắt buộc → Finding vàng.
10. **Gate fail-closed:** không đọc được policy/kill switch → không chi.
11. **Mỗi hóa đơn chi tối đa một lần:** ràng buộc duy nhất trong DB ledger.

## 6. Mandate và chế độ chi

Theo tinh thần AP2: chủ chuỗi ký **mandate** (chế độ: chỉ đối soát / hỏi trước khi chi / tự chi; ≤ 30 triệu/HĐ, ≤ 50 triệu/ngày; danh sách NCC được tự chi). Bật tự chi cần xác thực mạnh (QT-06). Không có "Always allow" cho thanh toán. Tự hạ quyền theo QT-03. Kill switch của MoMo là policy flag Gate đọc.

## 7. Console MoMo

| Vai | Việc | Cơ chế |
|---|---|---|
| Chuyên viên rủi ro | Hàng chờ cảnh báo, case, gắn cảnh báo chéo, bật kill switch | v1: hàng chờ theo thời gian, case đơn giản. Lộ trình: điểm rủi ro, gom cụm, đồ thị |
| Trưởng nhóm rủi ro | Duyệt gỡ kill switch, duyệt chặn cứng | Maker-checker (người đề xuất ≠ người duyệt) |
| CSKH | Tra bằng chứng khi khiếu nại | Mã ticket bắt buộc; ghi log mọi lần xem; che PII mặc định. Lộ trình: break-glass |
| Quản trị nền tảng | Quản lý tool registry, tắt bot | Chỉ số chất lượng bot. Lộ trình: duyệt template marketplace |
| Tuân thủ *(lộ trình)* | Chỉ đọc audit, báo cáo SIMO | Audit chỉ-ghi-thêm |

| Hành động | Hệ quả | Quyền |
|---|---|---|
| Cảnh báo chéo | Mềm: hóa đơn chưa chi của cửa hàng khác được đánh giá lại, ra 🟡 bắt buộc xác minh (F3) | 1 chuyên viên |
| Chặn cứng | Chỉ theo danh sách chính thức (SIMO, thuế) | Maker-checker |
| Kill switch (indicator / cửa hàng / bot / tool / tắt tự chi toàn mạng) | Gate chặn | **Bật: 1 người** (khẩn cấp). **Gỡ: maker-checker** |

Quan sát agent: mỗi job sinh trace theo OpenTelemetry GenAI (`invoke_agent`, `execute_tool`); console xem được "bot nào, tool nào, bằng chứng gì" cho mọi quyết định.

## 8. Ngoài phạm vi

- Phạm vi v1 và danh sách lộ trình: [problem-definition.md mục 6c](../01-requirements/problem-definition.md).
- Không làm: người dùng cắm tool/MCP mới; bot nhắn trực tiếp nhau; nguồn vào thật (chỉ adapter giả lập); agent phía MoMo.
- Frontend v1 (hàng chờ duyệt, thẻ duyệt 5 dòng, console tối thiểu, nút reset) trong phạm vi; thiết kế UI bàn riêng.

## 9. Quyết định đã chốt và lý do

| Ngày | Quyết định | Lý do |
|---|---|---|
| 26/11/2026 | Multi-agent **chuyên môn hóa theo vai nghề**, 6 vai (Thu mua và Công nợ tách riêng) | Chủ chuỗi gánh việc của cả phòng tài chính; bài toán chia song song được (Kim et al. 2025) |
| 26/11/2026 | Có **Kế toán trưởng** điều phối trung tâm | Điều phối trung tâm chặn lỗi lan 4,4× so với 17,2× (Kim et al. 2025) |
| 26/11/2026 | **Thanh toán không do agent nào thực hiện**; Thủ quỹ chỉ đề xuất; Payment Gate (code) thực thi | Tách bạch nhiệm vụ (người duyệt ≠ người chi); AP2 tách payment mandate khỏi agent |
| 26/11/2026 | **Bot là ranh giới quyền**; tool chỉ chọn trong registry chỉ-đọc | Ngược Grok Bot (dùng tài khoản làm ranh giới, bot chung credential) |
| 26/11/2026 | **Bot không nhắn trực tiếp nhau** (chỉ qua Kế toán trưởng, sau khi core lọc); nhãn nguồn gốc theo mọi Finding | *Can CaMeLs Talk?* (2026) |
| 26/11/2026 | **Gộp = mức nặng nhất**, bằng code | Tranh luận có thể hội tụ sai mà tự tin (Du et al. 2024) |
| 26/11/2026 | Tạo bot qua **form** (v1) hoặc chat (lộ trình), cùng manifest, chủ chuỗi duyệt | Không bot nào tự cấp tool |
| 26/11/2026 | **Thế giới giả lập** thay nguồn vào thật | Demo sandbox; agent điều tra qua tool |
| 26/11/2026 | Không "Always allow" cho thanh toán | QT-06 |
| 26/11/2026 | **4 mặt phẳng**; risk plane chỉ nhận indicator | Bảo vệ dữ liệu; mô hình chia sẻ tín hiệu bằng định danh băm của các consortium chống gian lận |
| 26/11/2026 | **Service-based architecture**: 3 image nghiệp vụ (`core`, `agent-runtime`, `payment-gate`) + `sim-world` cho demo/test, 1 Postgres chia schema, mỗi schema một chủ ghi | Đội 3 người; tách theo ranh giới tin cậy và kiểu tải, không tách theo bot (Richards & Ford; Fowler MonolithFirst) |
| 26/11/2026 | **agent-runtime không có credential DB**; chỉ gọi `internal-api` bằng capability token theo job | Hạ tầng đảm bảo "bot là ranh giới quyền"; agent bị chiếm chỉ đọc được một job trong vài phút |
| 26/11/2026 | Console là tiến trình riêng của `core`, chỉ mạng nội bộ, DB role riêng | Lỗi phía merchant không chạm chức năng xem chéo nhiều cửa hàng |
| 26/11/2026 | Finding có `reason_codes` (enum) tách khỏi `reason` (chữ tự do, untrusted); Kế toán trưởng LLM chỉ đọc enum | `reason` do bot viết sau khi đọc dữ liệu bẩn, có thể mang câu lệnh giấu |
| 26/11/2026 | Lỗi bot = vàng; Gate fail-closed | An toàn trước tiện lợi |
| 26/11/2026 | **sim-world** là service riêng giả lập mọi hệ thống bên ngoài, kể cả hạ tầng thanh toán | Gate gọi rail qua HTTP như gọi MoMo thật; đổi sang hệ thật chỉ đổi adapter; test E2E và demo điều khiển qua `/scenario` |
| 26/11/2026 | **Đối soát** định kỳ ledger của Gate với sổ của rail | Hai sổ có thể lệch (mất callback, trừ sai); lệch → cảnh báo console |
| 26/11/2026 | **Đầu vào là hóa đơn điện tử** (XML qua email/tải lên/MoMo bill pay; ảnh-PDF luôn vàng); module `ingest` bằng code parse, kiểm tổng, chống trùng, lưu file gốc bất biến | Bám BR-01, BR-14; tách việc parse (code, xác định) khỏi việc hiểu (agent) |
| 26/11/2026 | 🔴 = khóa tới khi gỡ nguyên nhân; cảnh báo chéo = 🟡 bắt buộc xác minh; escrow cho NCC mới vào TK `escrow_only`, gắn PO; cảnh báo chéo đánh giá lại hóa đơn chưa chi; trần 30/50tr là policy nền tảng (D5–D9) | Rà soát drift BRD: kịch bản si-rô và Bẫy cuối phải chạy được; QT-01, QT-07 |
| 26/11/2026 | Kill switch: bật 1 người, gỡ 2 người | BR-12 "ngắt khẩn cấp" |
| 26/11/2026 | Ngân sách bot 20 giây, job ≈ 30 giây, tiến trình qua SSE | NFR tốc độ |
| 26/11/2026 | Cắt phạm vi v1: memory, marketplace, shadow, tạo bot qua chat, gom cụm/đồ thị/SIMO report, đối soát rail để lộ trình | Hạn 03/12, đội 3 người; dành công cho frontend |
| 26/11/2026 | ~~Workflow song song cố định ở ngoài~~ → **Agent điều phối ReAct theo loại việc** (`investigate_invoice`, `question`, `report`); bot chuyên môn là tool (agents-as-tools); an toàn bằng rào chắn code: bot bắt buộc là điều kiện hoàn tất, màu do code, điều phối không đọc chữ untrusted, không tool hành động, số phải có trích dẫn. LangGraph, trace OpenTelemetry | Không tối ưu cho một use case: người dùng còn hỏi đáp, thống kê; thêm việc mới = thêm cấu hình, không thêm graph ([agent-runtime.md](../03-agents/agent-runtime.md)) |
| 26/11/2026 | **v1 có hỏi đáp cơ bản** (hội thoại chỉ-đọc, tool thống kê viết sẵn, đề xuất hành động thành nút) | Yêu cầu của đội; giữ tính linh hoạt của sản phẩm |
| 26/11/2026 | **sim-world chỉ là giả lập gọn**: Gate và kiểm tra hệ thống chỉ đọc DB, không gọi SIMO/CSKH/tra MST | Không cần thật tới mức gọi hệ thống ngoài; bớt độ trễ và chỗ hỏng |
| 26/11/2026 | **Làm data trước, skill sau**: bộ dữ liệu sim-world + bộ ca thử có nhãn là đặc tả của agent | Skill chỉ viết đúng khi biết tool trả gì và đáp án đúng là gì |
| 26/11/2026 | **Model/provider LLM cho agent: chưa chốt**, thảo luận sau. Code chỉ gọi port `LLM`; model chọn qua `ModelConfig`/env; test dùng Replay | Chưa đủ dữ liệu eval để chọn; giữ đổi model = đổi cấu hình |
| 26/11/2026 | Contract-first: OpenAPI + JSON Schema trong `contracts/` | Đội dùng AI agent để code; contract là thứ giữ các service độc lập và sinh test tự động |
| 26/11/2026 | **Chat trực tiếp với từng bot** trên UI = hội thoại có `context.bot_id`; vẫn là job `question` qua Kế toán trưởng, nhưng chỉ được hỏi bot đó. Bot chuyên môn không trả chữ tự do thẳng cho người dùng | Người dùng muốn hỏi đúng "phòng ban"; giữ mô hình Dual LLM (bot đọc dữ liệu bẩn không viết thẳng ra UI) |
| 26/11/2026 | **Một tiến trình = một cổng = một tiền tố** (thay cho "v1 chạy chung một `core-api`"); Gate không gọi API core, báo kết quả qua `ledger.outbox`; core tự gộp màu khi job hoàn tất (runtime chỉ gửi Finding và tờ trình) | Tránh nhập nhằng cổng; console không lộ ra public; agent-runtime bị chiếm cũng không quyết được màu ([05-api](../05-api/README.md)) |
| 26/11/2026 | Chốt persona **chuỗi F&B 15 quán + 1 bếp trung tâm** (~45 NCC, ~550 HĐ/tháng — giả định của nhóm; ≤ 100 lao động có BHXH, thuộc DN vừa theo NĐ 80/2021), thay thế số liệu BRD §5.1; **giữ nguyên trần tự chi D9** (30 triệu/HĐ, 50 triệu/ngày) | Quy mô 5 quán quá nhỏ để chứng minh cần đội agent; 16 điểm tạo đủ tình huống giao thẳng vs bếp trung tâm, điện nước nhiều điểm và duyệt hàng loạt cho phần chi 50–80 triệu/ngày vượt trần ngày, vẫn nằm trong ngưỡng DNNVV ([persona.md](../04-data/persona.md)) |
| 26/11/2026 | Cập nhật chuẩn XML HĐĐT sang **QĐ 1233/QĐ-CT (27/08/2026)** (NĐ 254/2026, TT 91/2026); bộ `ingest` nhận `PBan` ∈ `{2.0.0, 2.0.1, 2.1.0, 2.1.1}`, parse theo `local-name()` và trích STK người bán từ `NBan/STKNHang`, `TTKhac`, `DLQRCode` (tất cả `untrusted`) | QĐ 1271 đã hết hiệu lực; ngày demo 03/12/2026 nằm trong giai đoạn chuyển tiếp `2.1.0`/`2.1.1` (đến 31/12/2026) và `DSig`/`XAdES` (đến 09/04/2027); 10 mẫu thật cho thấy STK và thứ tự thẻ lệch giữa các TCGP ([einvoice-xml.md](../04-data/einvoice-xml.md)) |
| 26/11/2026 | Đồng bộ enum tra cứu thuế của `sim-world` và tool `tax` theo mã thật của Cục Thuế: 10 mã trạng thái MST (`TT 90/2026`: `00`–`10`, không có `08`) và mã cổng HĐĐT (`tthai` `1`–`6`, `ttxly` `0`–`8`, `bhphap`) | Tránh enum tự đặt (`valid/replaced/...`) lệch cổng thật; giữ thống nhất giữa `sim-world`, `internal-api`, tool `tax` và bộ dữ liệu demo ([sim-world-api.md](../05-api/sim-world-api.md)) |
| 26/11/2026 | **Idempotency theo `(tenant_id, sha256)` chạy trước bước chống trùng** trong `ingest` (cùng file → no-op trả hóa đơn đã có; chỉ file khác `sha256` trùng `(MST, ký hiệu, int(số))` mới là `DUPLICATE_INVOICE`) và **chính sách trùng hỗn hợp** (`upload` trả `409` không lưu; `email`/`bill_pay` lưu kèm `duplicate_of` + Finding đỏ) | Polling hộp thư kiểu at-least-once không được biến thành tín hiệu gian lận `DUPLICATE_INVOICE` hay kích hoạt tự hạ quyền `auto_pay_suspensions` (QT-03); đồng thời `upload` báo lỗi ngay còn `email`/`bill_pay` giữ dấu vết gian lận bên ngoài ([einvoice-xml.md §4](../04-data/einvoice-xml.md), [merchant-api.md §2](../05-api/merchant-api.md)) |
| 27/11/2026 | **Kỳ điện nước đang xét không nằm trong baseline của chính nó**: `utility_readings` seed là 12 tháng *trước* kỳ hóa đơn mới (`2025-11`..`2026-10`), kỳ `2026-11` chỉ có ở `bills.json` (một hóa đơn/tài khoản). **PO ghi giá hợp đồng** (chưa VAT), `total_vnd` gồm VAT. **TRAP_02** dùng công ty bình phong của Tenant B (MST khác, TK công ty `verified`, có PO/GRN) chỉ chung **SĐT** với người bán si-rô BRD_04 | Poller bỏ qua hóa đơn có kỳ đã tồn tại nên ca rò nước BRD_06 không bao giờ được ghi; PO chép giá hóa đơn che mất lệch giá/quy cách; TRAP_02 cũ cùng MST nằm trong `tax_risk_list` nên đã đỏ (`blocked`) trước cảnh báo, F3 không kéo về được |
| 27/11/2026 | **Siết chặt bất biến Escrow & Payment Gate**: giải ngân cọc bắt buộc `approved amount_vnd == escrow.amount_vnd` và `approved payee_account_id == escrow.vendor_account_id` kèm đánh giá lại `intent_hash` + toàn bộ policy (lệch → `422 GATE_DENIED` với `ESCROW_MISMATCH`); một `approval_id` cấp vốn tối đa một escrow vĩnh viễn (`UNIQUE approval_id → escrow_id`, gọi lại trả cọc gốc ở mọi trạng thái, sau hoàn/thất bại phải có approval mới); hết hạn ủy quyền `AUTHORIZATION_TIMEOUT` chỉ ủy quyền lại nếu approval còn `active` và chưa hết hạn, ngược lại CAS về `pending_approval`; idempotency rail cho thẻ/cọc dùng lại `POST` cùng key + cùng body và khóa giải ngân/hoàn theo thao tác (`rel_<escrow_id>`, `ref_<escrow_id>`) | Chặn giải ngân sai số tiền/tài khoản trên rail không hỗ trợ giải ngân một phần, chặn tái sử dụng một approval cho nhiều lần giữ cọc, đồng bộ hành vi timeout giữa `gate-api.md` và `events.md`, và đảm bảo tra cứu trạng thái rail an toàn khi timeout ([payment-gate.md](payment-gate.md), [gate-api.md](../05-api/gate-api.md), [events.md](../05-api/events.md), [sim-world-api.md](../05-api/sim-world-api.md)) |
| 27/11/2026 | **Siết chặt ranh giới điều phối & token năng lực**: `BotAnswer.facts[].key` bắt buộc thuộc enum `FactKey` do registry sở hữu và giá trị chuỗi chỉ nhận từ trường `provenance = trusted`; `QuestionHistoryMessage` với `role = assistant` chỉ mang `{message_id, citations}` (không chữ tự do); `CapabilityTokenClaims` tách `oneOf` theo `sub` (`supervisor` bắt buộc `bot_version = null` và cấm `inbox`/`chat_messages`/`invoices`, bot bắt buộc `bot_version >= 1`, `exp - iat <= 120 s`); `gate.yaml` khai báo ma trận quyền gọi `x-allowed-callers` cho từng operation | Ngăn buôn lậu prompt/chữ `untrusted` qua key/value của `BotAnswer` hay lịch sử hội thoại sang `chief-accountant`, và biểu diễn bất biến ranh giới quyền bằng schema máy đọc được ([internal-api.md](../05-api/internal-api.md), [gate-api.md](../05-api/gate-api.md), [schemas.md](../05-api/schemas.md)) |
| 27/11/2026 | **Chuẩn hóa số nguyên an toàn, mốc thời gian băm và phân biệt schema hợp đồng**: giới hạn mọi số tiền VND trong `[-9007199254740991, 9007199254740991]` (`MoneyVnd` từ `0`) và `paymatch-hashing` từ chối số nguyên ngoài ngưỡng; chuẩn hóa mọi `Timestamp` trong payload băm về UTC `YYYY-MM-DDTHH:MM:SSZ` (bỏ phần thập phân giây, gồm `verification.at`); dùng chung `IndicatorRef` (`value_hash` đúng 64 ký tự hex) ở mọi sự kiện rủi ro; tách `oneOf` theo `type` cho webhook rail, ràng buộc `if/then` cho `EvaluateResponse` (`ALLOW` bắt buộc `payee_account_id != null`), `IntentGateDeniedProblem` (kèm `payment_intent` `denied`) và `job.progressed` (`text_delta` chỉ khi `type = answer.delta`) | Đảm bảo Python và TypeScript sinh cùng một hash RFC 8785 không lệch độ chính xác hay định dạng múi giờ, và kiểm chứng được các điều kiện ràng buộc bằng JSON Schema + test âm ([schemas.md](../05-api/schemas.md), [events.md](../05-api/events.md)) |
| 27/11/2026 | Finding lỗi fail-closed (`BOT_TIMEOUT`/`BOT_INVALID_OUTPUT`, `evidence` rỗng) được miễn kiểm `prefetch` khi nộp, core áp sàn vàng | Bot hết giờ trước khi kịp prefetch vẫn để lại Finding vàng thay vì làm cả job `:fail` ([internal-api.md](../05-api/internal-api.md)) |
| 27/11/2026 | **Không chi số tiền ≤ 0**: Gate có luật cứng `NON_POSITIVE_AMOUNT` (DENY cho intent hóa đơn, tạo cọc, giải ngân); core đặt trạng thái mới `no_payment_due` cho hóa đơn tổng ≤ 0 ở 🟢/🟡 (🔴 vẫn `blocked`). v1 không tự trừ số điều chỉnh vào hóa đơn khác | Hóa đơn điều chỉnh giảm (`EDGE_XML_ADJUST_NEG`, −1.620.000 đ) không phải khoản phải trả; không có luật thì nó vào hàng chờ chi với số âm, có thể làm sai hạn mức ngày hoặc chuyển ngược chiều. Tự trừ cần sổ "NCC nợ lại" và biên bản bù trừ, để lộ trình |
| 27/11/2026 | **Client không tự tính hash**: `action_hash` luôn lấy từ endpoint xem trước của core; thêm `POST /m/invoices/{id}/approval-preview {verification}` cho duyệt có gọi lại xác minh | Chỉ một bản cài đặt JCS/SHA-256 (`paymatch-hashing`), tránh hai bản Python/TypeScript lệch nhau; màn TRAP_02 không phụ thuộc thư viện băm phía trình duyệt |
| 27/11/2026 | `fraud-control` được cấp thêm tool `invoices` và `official_fraud_list` | Bảng mã lý do đã giao cho bot này `HIDDEN_INSTRUCTION` (câu lệnh giấu trong chữ hóa đơn) và `OFFICIAL_FRAUD_LIST` (SIMO); thiếu hai tool thì bot không có dữ liệu để sinh mã |
| 27/11/2026 | **Runtime không bao giờ hạ mã đỏ do bot đánh giá nội dung** vì trích dẫn sai; chỉ bỏ mã đỏ do tool trusted quyết định khi output âm | Trích dẫn lệch một ký tự từng làm `HIDDEN_INSTRUCTION` rơi xuống vàng (duyệt được). Báo nhầm chỉ khóa một hóa đơn, gỡ theo 6b |
| 27/11/2026 | **Khóa API LLM theo từng bot** qua env `LLM_API_KEY_<BOT_ID>`, mặc định `LLM_API_KEY` (chỗ chờ, provider chưa chốt) | Tách hạn mức/chi phí và thu hồi riêng từng bot; khóa chỉ ở env của `agent-worker` |
| 27/11/2026 | Thêm dependency `psycopg[binary]` (driver Postgres của Gate) và `testcontainers[postgres]` (chỉ dev, test DB) | Bất biến tiền (chi tối đa một lần, khóa ngân sách ngày) chỉ kiểm được trên Postgres thật; `testcontainers` tự bật/tắt DB trong test, đổi lại `make test` cần Docker |
| 27/11/2026 | **Siết chặt bảo mật & đồng thời của `core` (B1–B6, I1–I10)**: tách login role không-superuser theo tiến trình (`merchant_api`, `internal_api`, `worker`, `migrator`), cô lập `jobs:claim` qua hàm `SECURITY DEFINER` hẹp và chạy mọi thao tác job/tool sau claim dưới RLS `merchant`; thay con trỏ `seq` của outbox bằng bảng biên nhận `core.outbox_receipts(source, event_id)`; rào chắn lease nguyên tử (`FOR UPDATE` / guarded `UPDATE`) cho mọi ghi nhận của job; tính độ phủ hoàn tất theo đúng `attempt` hiện tại (prefetch lỗi/rỗng/bị thu hồi = sàn vàng) và kế thừa bằng chứng đỏ từ lượt trước; tách projection sạch định dạng cho `invoice_search`/`invoice_explain` của điều phối; khóa đồng thời `ingest` theo `(tenant_id, khóa nghiệp vụ)` bằng `pg_advisory_xact_lock` + `ON CONFLICT (tenant_id, sha256)`; dùng đồng hồ hệ thống (wall clock) cho JWT/lease/preview 5 phút và đồng hồ nghiệp vụ cho lịch/demo; SSE đọc luồng trực tiếp tới khi hoàn tất/ngắt kết nối; giới hạn kích thước tải lên/tải về/XML theo cấu hình; không publish cổng 8003 ra host | Đóng toàn bộ lỗi rò rỉ RLS, bỏ sót sự kiện outbox khi commit đảo thứ tự, race tạo 2 hóa đơn trùng hoặc ghi đè lease sau handoff, lọt chữ do NCC điều khiển vào điều phối, và giữ luồng SSE sống trong demo ([data-model.md](data-model.md)) |
| 27/11/2026 | Thêm dependency `python-multipart` cho `core` | FastAPI cần để nhận upload hóa đơn multipart (`POST /m/invoices:upload`) |
| 27/11/2026 | **Compose tự chạy migration + seed** (service một lần `core-migrate`, các service core và Gate chờ nó xong); **mỗi tiến trình core dùng đúng khóa Gate của mình** (`GATE_MERCHANT_API_KEY`, `GATE_INTERNAL_API_KEY`, `GATE_CORE_WORKER_KEY`); thêm `agent-worker` | Chạy thử: image không build (workspace source), role DB chưa có, và mọi lệnh core → Gate bị 401 vì cả ba dùng một khóa Gate không biết |
| 27/11/2026 | **Số điện thoại người bán trên XML (`NBan/SDThoai`) thành indicator `phone`** (chỉ băm) | Kẻ gian BRD_04 chưa có trong registry nên SĐT chỉ nằm trên XML; thiếu nó thì cảnh báo chéo không bao giờ chạm NCC bình phong của tenant B (TRAP_02) |
| 27/11/2026 | Đọc quy cách đóng gói bằng regex là **tạm thời**; ưu tiên cụm cùng loại bao bì với `pack_spec` | Sửa lỗi "hộp 1L (thùng 12 hộp)" đọc thành 1 (gây `PACK_SIZE_CHANGED` + `PRICE_ABOVE_CONTRACT` oan). Phương án tổng quát chưa chốt (tools.md) |
| 26/11/2026 | **Web demo chạy trên sandbox trong trình duyệt** (`apps/web/src/sandbox/`): bản giả lập core, Payment Gate và rail/OTP của sim-world, dùng đúng tên trong docs; bot điều tra là bản giả xác định | Hạn 03/12 cần demo chạy đủ vòng duyệt, chi, gỡ đỏ trước khi service xong; thay từng phần bằng HTTP khi service lên ([sandbox-demo.md](../04-data/sandbox-demo.md)) |
| 27/11/2026 | **`apps/web` chỉ là UI của người dùng merchant** (chủ chuỗi, kế toán, quản lý quán), chỉ gọi `/m/*` và `/sim/*` khi demo. UI console của MoMo là app riêng `apps/console` do đội console làm: origin và cổng riêng, đăng nhập SSO nhân viên, chỉ gọi `/console/*`; hai app chỉ dùng chung code qua `packages/`. Bảng điều khiển demo (kịch bản sim-world, nút đóng vai console phát cảnh báo chéo) nằm ngoài khung app merchant và chỉ có khi `DEMO_MODE` | Dữ liệu và quyền của console (xem chéo nhiều cửa hàng, kill switch) không được lộ sang phía merchant; có test chặn mã merchant gọi `/console/` |
| 27/11/2026 | **Landing page công khai trước đăng nhập** trong `apps/web`: tiếng Anh mặc định, nút chuyển tiếng Việt (lưu trên máy); hai lối vào là tài khoản cửa hàng (đăng nhập merchant) và console nhân viên MoMo (chỉ là liên kết tới app console theo `VITE_CONSOLE_URL`, không có mã console trong `apps/web`). Khu làm việc sau đăng nhập vẫn tiếng Việt | Người xem demo và giám khảo đọc tiếng Anh; chủ chuỗi dùng tiếng Việt; console giữ đúng ranh giới ở dòng trên |
| 27/11/2026 | **Console chia theo vai và lấy "việc của tôi" làm trang đầu** (`apps/console`): mỗi vai chỉ thấy trang console-api cho phép; trang đầu gom việc đang chờ người đó (duyệt của người thứ hai, cảnh báo mới, bot cần xem) theo mức gấp; mỗi cảnh báo có gợi ý bước tiếp do code chọn theo nguồn và số cửa hàng; đội bot hiện **7 bot hệ thống gộp mọi cửa hàng**, không phải cửa hàng × bot, bot vượt ngưỡng hiển thị lên đầu. Demo chạy trên bản giả lập console-api trong trình duyệt, không chung dữ liệu với sandbox merchant | Nhân viên rủi ro không phải dò từng trang; số bot không tăng theo số cửa hàng; hành động nguy hiểm luôn nói rõ hệ quả và ai phải duyệt ([sandbox-demo.md §2b](../04-data/sandbox-demo.md)) |
| 27/11/2026 | **Sự cố agent là một bản ghi riêng, ngắt khẩn cấp chỉ là bước khoanh vùng** (console-api.md §7, đề xuất): mỗi sự cố có loại, mức `sev1–3` (có mức sàn theo loại, phân vân thì chọn cao), một người chỉ huy, khung giờ lỗi; các bước xử lý theo loại do code đánh dấu từ timeline; khắc phục ngoài ngắt khẩn cấp gồm chế độ an toàn (`auto_pay_global`), rollback bot về version đã duyệt, chuyển mô hình dự phòng, **kiểm tra lại hóa đơn bot đã xử lý trong khung giờ lỗi** (chưa chi → điều tra lại, đã chi → báo cửa hàng đối soát); đóng sự cố cần postmortem có ca test hồi quy và trưởng nhóm khác chỉ huy duyệt. Trang Lỗi bot gộp lỗi theo bot × tool × loại để truy nhanh | Ngắt chỉ chặn lỗi lan tiếp, không sửa những quyết định bot đã ra khi đang hỏng; với tiền, khoản đã duyệt sai trong khung giờ lỗi mới là rủi ro chính. Theo NIST SP 800-61 và runbook vận hành agent (giữ trace trước khi rollback, safe mode chỉ đề xuất không thực thi, mỗi sự cố thành một ca test) |
| 28/11/2026 | Thêm devDependency `@playwright/test` cho `apps/web` (chạy bằng Chrome có sẵn, `channel: chrome`); e2e ở `apps/web/e2e/`, chạy `make test-e2e` | Nối UI vào backend thật từng phần, mỗi phần cần kiểm lại hiệu ứng và luồng nghiệp vụ trên trình duyệt thật, lặp lại được |
| 28/11/2026 | **Chốt provider LLM**: endpoint tương thích OpenAI Chat Completions (proxy của đội, URL trong `LLM_BASE_URL`), model dòng OpenAI "6 luna" (rẻ), mức suy luận mặc định; adapter httpx, không thêm SDK; v1 một khóa chung | Đội đã có provider; ưu tiên kết luận đúng và hiểu luồng, chấp nhận độ trễ của agent thật |
| 28/11/2026 | **Nới ngân sách thời gian cho agent thật** và đưa ra cấu hình: job điều tra 300 s, hỏi đáp 120 s, báo cáo 180 s (`BUDGET_*_SECONDS` của core), mỗi bot 180 s (`BOT_TIMEOUT_S`), mỗi lời gọi LLM 90 s, `max_tokens` 8192 (seed `ModelConfig`, model `gpt-6-luna`) | Đo thật: một lời gọi có tool mất ~17 s; ngân sách cũ 30 s/job, 20 s/bot sẽ cắt ngang và ra vàng `BOT_TIMEOUT`, tức kết luận sai chứ không chỉ chậm. Người dùng chấp nhận độ trễ |
| 28/11/2026 | **Đầu ra bot bị ép theo schema** (`response_format` JSON schema chặt theo từng bot: chỉ mã lý do bot sở hữu + `CUSTOM`, mẫu id của `EvidenceRef`) | Chạy thật lần đầu: 52 trích dẫn sai loại id, 34 mã lý do tự nghĩ ra → `BOT_INVALID_OUTPUT` ở hầu hết bot. Ép ở nguồn thay vì chỉ dặn trong prompt |
| 28/11/2026 | **`vendor_registry` trả `invoice_account_match` do code tính** (so số TK đầy đủ trên hóa đơn với danh bạ) | Bot chỉ thấy số TK đã che nên đoán "lệch" và báo đỏ `PAYEE_CHANGE_REQUEST` cho hóa đơn cà phê sạch; so khớp là việc của code |
| 28/11/2026 | **Finding chỉ có `OK` luôn xanh**; skill nói rõ: trùng hóa đơn = cùng MST + ký hiệu + số; điều kiện VAT không tiền mặt đã thỏa khi chi qua PayMatch; `REQUIRE_APPROVAL` và không có tin nhắn là bình thường; ý định của người mua không phải bất thường (problem-definition §8 Q1) | Lỗi hiểu nghiệp vụ thấy ở lần chạy thật thứ hai: cà phê định kỳ bị coi là trùng, mọi hóa đơn ≥ 5 triệu bị vàng VAT, thủ quỹ vàng mà ghi `OK` |
| 28/11/2026 | **Nghi vấn TK nhận tiền không có trích dẫn nội dung → vàng `PAYEE_VERIFICATION_REQUIRED` + bắt buộc gọi lại** (thay cho "vẫn đỏ") | Chạy thật: bot báo đỏ đổi TK cho hóa đơn sạch dù code xác nhận STK khớp danh bạ. Trường hợp STK lạ vẫn đỏ do code so số TK; bắt buộc gọi lại giữ an toàn mà không khóa nhầm hóa đơn |
| 28/11/2026 | **Skill bot có sẵn seed từ `plugins/bots/<id>/skill.md`** (bỏ bản tóm tắt trong `default_bots.py`) | DB đang chứa skill rút gọn 1–2 câu nên agent thật không thấy checklist; test lại dùng file đầy đủ. Một nguồn duy nhất |
| 28/11/2026 | **web đọc SSE bằng `fetch` + bộ đọc luồng tự viết** (không thêm `@microsoft/fetch-event-source`) | Chỉ hai luồng (`/m/events`, `/m/jobs/{id}/events`), bộ đọc ~40 dòng có test; giữ nguyên Bearer trong header, `Last-Event-ID` khi nối lại. Đổi sang thư viện nếu cần retry/backoff phức tạp hơn |
| 28/11/2026 | Hủy intent `authorized` khi chủ chuỗi từ chối / hủy chi / điều tra lại do core-worker làm khi xử lý `invoice.status_changed`; merchant-api không gọi Gate | Gate chỉ cho core-worker gọi `:cancel`, nên thao tác intent tập trung ở worker và outbox cho phép thử lại. Trước đây `:reject` gọi Gate bằng khóa merchant và bỏ qua lỗi nên không hủy được intent |
| 28/11/2026 | **Một endpoint xem trước chung cho step-up ngoài duyệt hóa đơn**: `POST /m/step-up-previews {action, resource_id, payload}` → `action_hash`; payload từng thao tác chốt ở schemas.md §4; `:approve` xác minh TK nhận thêm `evidence_note?` (bằng chứng `escrow_only`, nằm trong hash) | Bảy thao tác cần OTP chưa có payload_hash. Một luật, một endpoint không lưu trạng thái thay vì bảy preview riêng; client vẫn không tự băm. Thao tác lấy payload từ DB (xác minh TK, hợp đồng) để hash phủ đúng thứ chủ chuỗi đang xem |
| 28/11/2026 | **Tên TK NCC kiểm bằng so tên đã chuẩn hóa; chỉ xác minh `verified` đã duyệt mới gỡ `PAYEE_CHANGE_REQUEST`** | F12 ghi "đúng tên tổ chức và khớp MST" mà chưa có luật: code so tên NCC sau chuẩn hóa (TK cá nhân không trùng nên bị chặn), MST do cuộc gọi lại xác nhận. Kiểm hệ thống trước đây coi cả xác minh `escrow_only` là TK hợp lệ, trái merchant-api §6 (escrow_only không gỡ khóa) |
| 28/11/2026 | **Core chốt giá PO tại lúc tạo và chuyển PO sang `received` khi xác nhận phiếu nhập**. Hủy PO và ghi phiếu nhập khóa cùng dòng PO. | PO giữ đơn giá hợp đồng để so với hóa đơn, và hủy PO không thể chạy đồng thời với xác nhận nhập hàng ([merchant-api.md §7](../05-api/merchant-api.md#7-chứng-từ-vận-hành)). |
| 28/11/2026 | **Cọc: core giữ bảng chỉ mục `escrow_links` (Gate vẫn là nguồn sự thật), core-worker phát hiện hủy PO/hết hạn bằng quét, giải ngân kích hoạt từ `goods_receipt.confirmed`, `escrow.held` và `approval.created`; `Invoice` thêm `purchase_order_id`**. `escrow-preview` không lưu trạng thái, `action_hash = H(create_escrow, purchase_order_id, payload_hash(intent_hash cọc, verification = null))`. | merchant-api không đọc được ledger của Gate và Gate không có endpoint liệt kê cọc, nên danh sách/lọc cần chỉ mục phía core; trạng thái trong chỉ mục do worker cập nhật từ `escrow.*`. Hủy PO chạy ở merchant-api (không được gọi `:refund`) nên worker quét PO `cancelled` thay vì thêm sự kiện mới. Web cần `purchase_order_id` để nối hóa đơn với PO trong màn hình cọc |
| 28/11/2026 | **F39: không soạn hoặc trả thư điều chỉnh khi từ chối `OTHER` hoặc hóa đơn mang mã trong `FRAUD_INDICATOR_REASON_CODES`**; hai route dùng chung hàm domain thuần, kiểm trước cả thư đã lưu. Lưu `invoices.rejection_reason_code` nullable bằng migration mới để GET nhớ lý do từ chối; hóa đơn rejected cũ thiếu lý do trả 404, không dùng mã điều tra. | Chủ sản phẩm đã chốt; `:reject` trả thư null, GET trả `404 NOT_FOUND`, kể cả thư gian lận đã lưu trước thay đổi. |
| 29/11/2026 | **F39d: GET thư nhận `reason_code?` để xem trước không lưu, khớp `:reject` (trừ note); rejected chỉ dùng lý do đã lưu, thiếu lý do trả 404.** Điều kiện vendor trong domain rule chung; DUPLICATE_INVOICE có thư nếu không gian lận. UI query theo lý do, màn rejected dùng thư thực tế. | Xem trước, kết quả từ chối và GET sau từ chối thống nhất; không đoán lý do cho dữ liệu trước migration 011. |
| 29/11/2026 | **F40: chi tiết thư điều chỉnh theo lý do từ chối đã chọn**, chỉ dẫn dòng tool có sai lệch tương ứng; lý do khác/không có dòng phù hợp dùng câu lý do. `cited_lines` theo dòng được liệt kê. | Tránh thư trùng hóa đơn/thiếu phiếu nhập chỉ nói giá lệch 0%; giữ toàn bộ số từ tool, không đổi API ([merchant-api.md §2](../05-api/merchant-api.md#2-hóa-đơn)). |
| 29/11/2026 | **F40b: thư `PRICE_ABOVE_CONTRACT` chỉ liệt kê dòng `delta_pct > 0`; thư `PACK_SIZE_CHANGED` gồm cả dòng không parse được quy cách.** | Khớp mức sàn từ output `price_check` (internal-api.md §3); không dẫn dòng rẻ hơn hợp đồng, không có dòng phù hợp thì dùng câu lý do. |
| 29/11/2026 | **F40c: thư `QUANTITY_ABOVE_NORM` chỉ dẫn dòng có `delta_quantity > 0`; tham chiếu phiếu nhập nếu có, nếu không dùng đơn đặt hàng.** | `within_norm = false` còn có thể do thiếu tham chiếu, không đủ chứng minh vượt số lượng; không có dòng phù hợp dùng câu lý do. Không đổi contract hay phép tính tool. |
| 29/11/2026 | T9a-1: merchant-api đọc trần từ policy `platform_limits` đang active (thiếu → `503 UPSTREAM_UNAVAILABLE`); ký mandate tạo version mới dưới khóa theo tenant; lịch sử mới nhất trước. Gỡ QT-03 ghi `lifted_at`/`lifted_by`, không đổi mandate version. Hai thao tác không phát event mới hoặc tự điều tra lại: events.md/flows.md chưa quy định handler đổi mandate | Giữ D4, D9; tái dùng kiểm proof một lần, idempotency và worker kiểm lại điều kiện khi xử lý `job.completed`. Duyệt hàng loạt ngoài phạm vi T9a-1 |
| 29/11/2026 | **Bulk approval**: GREEN không có mã khác `OK`, ở `pending_approval` trong `ask_first` và `auto_pay`; YELLOW chỉ khi tất cả reason codes thuộc cùng một rule và tổng ≤ ngưỡng. Queue và preview dùng chung hàm domain. Không mandate / `review_only` / RED / cần xác minh không đủ điều kiện. | Quyết định chủ sản phẩm T9a-2; D4 giữ owner-only, D9 giữ trần cho tự chi. Preview gắn user 5 phút, một lần; batch dùng khóa mandate như ký mandate, Gate fail-closed; phát lại event chuẩn của single approval. Kênh escrow bị loại với `NOT_BULK_APPROVABLE`, kể cả queue count; giải ngân chỉ nhận `method = single` (D-ESCROW-AUTO). Preview giữ tổng của mục bị loại bằng `SignedMoneyVnd \| null`. |
| 29/11/2026 | **T10a hội thoại: chỉ người tạo thấy hội thoại và job `question` của mình (kể cả S; O/A khác nhận 404); một câu hỏi chờ mỗi lúc; mọi cụm có chữ số trong câu trả lời phải khớp giá trị trích dẫn đã kiểm, không thì thay `[?]`.** Lịch sử phiên chụp vào `jobs.subject`, claim và `GET /m/jobs` chỉ trả `{conversation_id, message_id}`; `context.bot_id` lọc bot của phiên; `proposed_actions` lọc theo tenant, quán và vai; job hết lượt → tin `failed` + SSE `job.completed`. | Docs chỉ nói "con số không trỏ được tới tool_call bị gỡ" và để ngỏ câu hỏi thứ hai khi đang chờ, quyền xem job hỏi đáp: chọn cách chặt nhất. `answer.delta` mang chữ trả lời nên không mở cho người khác; claim/`Job` giữ đúng contract `additionalProperties: false` ([merchant-api.md §3a](../05-api/merchant-api.md#3a-hỏi-đáp-với-trợ-lý-v1)). |
| 29/11/2026 | **T10b job `question` chạy thật: runtime tự hoàn thiện trích dẫn; phiên mang `today` và `invoice_id`.** Mọi cụm có chữ số trong câu trả lời được runtime tra trong output trusted mà điều phối đã nhận (tool thống kê, fact bot đã được core kiểm) và tự thêm trích dẫn, không chỉ tin model; core vẫn kiểm như cũ. `answer.delta` gửi một lần với câu trả lời cuối, cụm không trích được đã thay `[?]`. Bot trong job `question` không prefetch, trả `BotAnswer` qua `/bot-answers`; điều phối chỉ nhận fact đã kiểm và mã lý do. Lượt cuối ngân sách bước nhắc model trả lời ngay; hết bước/giờ → câu trả lời một phần do code viết. `QuestionSessionContext` thêm `today` (đồng hồ core) và `invoice_id?` (kiểm lại quyền thấy lúc mở phiên); token vẫn `invoice_id = null`. | Core thay mọi số không trích được bằng `[?]`, nên trích dẫn thiếu là câu trả lời sai; model không biết ngày của đồng hồ demo nên không hiểu "tuần này"; `invoice_id` trong token sẽ mở tool gắn hóa đơn cho hỏi đáp, chưa chốt nên giữ cách chặt nhất ([agent-runtime.md §4](../03-agents/agent-runtime.md#4-rào-chắn-code-không-phụ-thuộc-llm), [internal-api.md §1](../05-api/internal-api.md#1-vòng-đời-job)). |
| 29/11/2026 | **T10c: `GET /m/bots` cho O A S**, chỉ bot hệ thống và tenant của người gọi, trả mảng `[Bot]` trực tiếp như `/m/tools`, gồm các version. | Quản lý quán cần chọn kênh bot (§3a); UI chỉ mở kênh cho bot enabled, chưa archived, khác chief-accountant, version hiện hành active và hỗ trợ question. Không mở thêm route bot. |
| 29/11/2026 (T10c3) | SSE `bot.finished` giữ `bot_id` khi không có `severity`; màu là tùy chọn với hỏi đáp | Bot hỏi đáp hoàn tất không phải kết luận rủi ro. Web giữ bản nháp/mã idempotency theo hội thoại, giới hạn thời gian HTTP và chỉ đọc lại SSE đã kết thúc một lần; không tính thời lượng qua đồng hồ demo/thực. |
