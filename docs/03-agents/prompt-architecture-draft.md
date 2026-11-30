# Đề xuất: kiến trúc prompt, gọi skill theo nhu cầu, lớp kiểm tất định

Trạng thái: **Bản nháp chờ duyệt (28/11/2026), chưa phải spec.** Khi được duyệt, nội dung chuyển vào `prompts-and-skills.md`, `agent-runtime.md`, `tools.md` và contract, rồi xóa file này.

Bản nháp đi kèm:
- `services/agent-runtime/prompts/business_context.md`: bối cảnh nghiệp vụ dùng chung.
- `plugins/bots/<id>/role.md`: vai của 6 bot.

## 1. Bốn lớp prompt

| Lớp | File | Dùng cho | Đổi bao lâu một lần |
|---|---|---|---|
| Khung an toàn | `prompts/safety_frame.md` (đã có) | mọi bot | hiếm |
| Bối cảnh nghiệp vụ | `prompts/business_context.md` (mới) | mọi bot + Kế toán trưởng | khi chốt quyết định nghiệp vụ |
| Vai | `plugins/bots/<id>/role.md` (mới) | một bot | khi đổi phạm vi bot |
| Danh mục skill | runtime sinh từ metadata | một bot | tự động |

Thứ tự trong system prompt: **khung an toàn → bối cảnh nghiệp vụ → vai → danh mục skill**. Tool vẫn đi qua function schema như hiện tại. Nội dung đầy đủ của skill chỉ vào ngữ cảnh khi bot gọi `load_skill`.

Kế toán trưởng: giữ `chief_accountant.md`, chỉ chèn thêm bối cảnh nghiệp vụ phía trước.

Phần nghiệp vụ trong `safety_frame.md` §3b (ý định người mua, `REQUIRE_APPROVAL`, không có tin nhắn) chuyển sang `business_context.md`. Khung an toàn chỉ còn lại các quy tắc an toàn.

## 2. Phân loại nội dung 6 skill hiện có

Mỗi skill hiện có 7 mục cố định. Mỗi mục được chuyển như sau:

| Mục trong skill | Chuyển về | Ghi chú |
|---|---|---|
| Khi nào dùng | **Vai** (trách nhiệm) + **metadata skill** (khi nào cần gọi) | |
| Dữ liệu cần (tool) | **Xóa** | Đã có trong mô tả tool và function schema. Chỉ giữ nghĩa nghiệp vụ của trường, đặt vào skill liên quan |
| Ý định của người mua | **Bối cảnh nghiệp vụ** | Đang lặp ở 2 skill |
| Các bước | **Skill thủ tục**, chỉ giữ bước cần phán đoán | Các bước kiểu "đọc cờ X thì gắn mã Y" thì xóa: code đã làm |
| Cách kiểm chứng | **Code** (bảng cờ → mã) + **khung an toàn** (quy tắc trích dẫn, provenance) | Gần như toàn bộ là luật tất định |
| Trả về (mã dùng được) | **Vai** (mức bot được báo) + **schema** | Schema theo bot đã ép danh sách mã |
| Khi nào báo đỏ | **Vai** + **sàn mức của code** | |

Chi tiết theo bot. Mã "→ code" là phần chuyển sang lớp tất định ở mục 4.

| Bot | Bối cảnh / vai | Code (tất định) | Skill thủ tục còn lại |
|---|---|---|---|
| procurement | ý định người mua; không trả theo giá hợp đồng; không báo đỏ | `delta_pct > 0` → `PRICE_ABOVE_CONTRACT`; lệch `pack_qty` → `PACK_SIZE_CHANGED` (đã có) | `contract_line_mapping`: ghép dòng ↔ `sku`, đọc quy cách, gọi `price_check`. `no_contract_pricing`: dòng không có trong hợp đồng hoặc NCC mới thì dùng `price_history` để tham khảo |
| accounts-payable | ý định người mua; chỉ so với PO/phiếu nhập | cờ `three_way_match` → `QUANTITY_ABOVE_NORM`, `NO_GOODS_RECEIPT` (đã có); trùng theo MST + ký hiệu + số do khâu nhận (đã có) | `three_way_match_review`: giao nhiều đợt, nhiều phiếu nhập, hàng về bếp trung tâm; khi nào tra `purchase_orders` / `goods_receipts` |
| fraud-control | không dùng số điện thoại trong tin nhắn; không tin nhắn là bình thường; mức báo | SIMO, cảnh báo chéo (đã có); so số tài khoản (`invoice_account_match`, đã có); STK lạ → đỏ (đã có) | `payee_change_investigation`: BEC, tên miền giả, Zalo giả, lịch sử xác minh F12, tài khoản cá nhân. `hidden_instruction_scan`: các mẫu prompt injection. `pressure_cues`: hối thúc, giả danh |
| tax | không kết luận gian lận; trả qua PayMatch đã là không dùng tiền mặt | mã cổng hóa đơn và MST → `INVOICE_NOT_FOUND_ON_PORTAL`, `MST_INACTIVE`, `TAX_RISK_LIST` (đã có); **`VAT_DEDUCTION_RISK` có quy tắc rõ** (mới): MST `04`/`09`/`10`, `ttxly ∈ {0,1,3}`, `tthai = 5`, NCC không có TK `verified` | `einvoice_status_reference`: bảng mã để diễn giải. `vat_deduction_judgement`: MST `02` lệch địa chỉ, hóa đơn điều chỉnh, tiền đi tới chỗ khác TK người bán |
| treasury | `REQUIRE_APPROVAL` là bình thường; chỉ đề xuất, không gom lệnh | **`OVER_LIMIT`** từ `payment_policy_preview.reasons` (`ABOVE_PER_INVOICE_LIMIT`, `ABOVE_DAILY_LIMIT`), **`LOW_BALANCE`** khi `balance_vnd` < số tiền (mới) | `payment_scheduling`: chọn `proposed_pay_on` theo hạn trả và dòng tiền; chọn kênh |
| branch-operations | dùng ít hơn không phải vấn đề; doanh thu tăng không hạ mức | `out_of_range` → `UTILITY_OUT_OF_RANGE` (đã có) | `utility_spike_investigation`: đối chiếu `momo_revenue` tháng này và tháng trước, phân biệt rò rỉ, công tơ, bán đông |

Kết quả: 11 skill ngắn (thay cho 6 checklist dài), mỗi bot 1–3 skill. Mỗi skill là một cách làm việc cụ thể, không phải bảng tra mã.

## 3. Cơ chế gọi skill

### 3.1 Bot thấy gì
Cuối system prompt, runtime sinh **danh mục skill** từ metadata của các skill trong manifest của bot:

```
## Skill có thể nạp
Gọi tool `load_skill` với `skill_id` khi việc đang làm cần. Có thể không nạp, nạp một hoặc nhiều.
- `payee_change_investigation@1`: Điều tra yêu cầu đổi tài khoản nhận tiền. Dùng khi email/chat nhắc tới tài khoản mới, hoặc invoice_account_match khác matches_verified.
- `hidden_instruction_scan@1`: ...
```

### 3.2 Nạp skill
- **`load_skill`** là tool nội bộ của runtime, nằm chung danh sách tool của bot, input `{"skill_id": "..."}`.
- Runtime trả nội dung skill (đã bỏ frontmatter) trong khối `<skill id="..." version="...">`. Đây là hướng dẫn do đội dev hoặc chủ chuỗi (qua duyệt) viết, nên **không** gắn nhãn dữ liệu untrusted như kết quả tool.
- **Không gọi internal-api:** nội dung skill đã có sẵn trong session grant (`BotSessionGrant.skills`), lấy theo quyền của bot. Thêm một endpoint nạp chậm chỉ tốn thêm độ trễ mà không thêm an toàn.
- Chỉ nạp được skill có trong grant của bot. `skill_id` lạ thì trả lỗi kiểu kết quả tool và không tính là lỗi của bot.
- Mỗi skill nạp tối đa 1 lần; nạp lại thì trả thông báo "đã nạp".
- `load_skill` **không tính** vào ngân sách 6 bước tool, nhưng vẫn nằm trong thời gian tối đa 180 s của bot.

### 3.3 Dữ liệu nạp trước (prefetch)
Prefetch gắn với **bot** (manifest), không gắn với skill, vì đó là dữ liệu vai đó luôn cần. Bỏ `prefetch` khỏi frontmatter của skill; `default_bots.py` đã khai báo prefetch theo bot.

Thêm vào prefetch các tool mà mã tất định cần: `tax_id_lookup` và `tax_risk_list` cho tax (input đã cho phép `{}`). Nhờ vậy mã của code không phụ thuộc việc bot có gọi tool hay không. Các tool prefetch đã có cơ chế kiểm "bắt buộc đã chạy" (`evaluate_mandatory_prefetch_coverage`).

### 3.4 Thay đổi contract (`core-internal.yaml`) và DB

| Chỗ | Thay đổi |
|---|---|
| `BotSessionGrant` | thêm `role_md: string` (bắt buộc) |
| `BotSkillContent` | thêm `name`, `description` (≤ 400 ký tự: làm gì + khi nào nạp), bắt buộc |
| `FindingSubmission` / `Finding` | thay `skill_version: int` bằng `skills_used: [{skill_id, version}]` (có thể rỗng). `prompt_hash` = hash(khung an toàn + bối cảnh + vai + danh mục) |
| DB `control` | `bot_versions.role_md`; `skill_versions.name`, `skill_versions.description`; migration |
| Seed | đọc `plugins/bots/<id>/role.md` và các skill trong `plugins/bots/<id>/skills/<skill_id>.md` (frontmatter: `skill_id`, `version`, `name`, `description`) |
| Bot người dùng (tạo qua form) | `role_md` = phần mô tả/hướng dẫn trong form; skill lấy từ thư viện kèm `description` |

### 3.5 Rủi ro và cách giữ an toàn
Rủi ro: bot không nạp skill và bỏ sót.
- Mọi mã **tất định** (mục 4) do code gắn, nên không phụ thuộc bot có nạp skill hay không.
- Mã **phán đoán** (đổi TK, TK cá nhân, câu lệnh giấu, hối thúc): **vai** đã nêu bot cần tìm gì; skill chỉ đi vào chi tiết cách tìm. Bot không nạp skill vẫn biết phải tìm gì.
- Eval ghi lại skill đã nạp ở từng ca để theo dõi. Không bắt buộc bot nạp skill nào, để giữ quyền tự quyết.

## 4. Lớp kiểm tất định

Nguyên tắc (sửa 28/11/2026, tránh bó agent): **code chỉ đặt sàn, theo một chiều.**
- Mã có quy tắc rõ trên dữ liệu tin cậy thì code tự gắn từ kết quả tool. Agent không xóa được và không hạ màu dưới mức đó.
- Agent **vẫn được báo thêm** bất kỳ mã nào trong phạm vi của mình, kể cả ở mảng code đã kiểm (ví dụ nghi trùng khi NCC đổi ký hiệu hóa đơn), miễn có trích dẫn. Runtime không bỏ mã chỉ vì code không tính ra; tờ trình ghi rõ "agent nghi, code không xác nhận".
- Báo nhầm được đo bằng eval (MT4 ≤ 10%) và sửa bằng prompt, không cấm bằng code.
- Giới hạn cứng chỉ còn: không chi tiền; không hạ dưới sàn của code; mã đỏ phán đoán phải có trích dẫn (nghi vấn TK không trích dẫn → `PAYEE_VERIFICATION_REQUIRED`).

| Mã | Ai quyết | Trạng thái |
|---|---|---|
| `DUPLICATE_INVOICE` | khâu nhận (MST + ký hiệu + số) | đã có; bot vẫn được báo nghi trùng có trích dẫn |
| `PAYEE_CHANGE_REQUEST` do STK lạ | core (`invoice_account_match`) | đã có |
| `PRICE_ABOVE_CONTRACT`, `PACK_SIZE_CHANGED` | core (`price_check`) | đã có; xem rủi ro bên dưới |
| `QUANTITY_ABOVE_NORM`, `NO_GOODS_RECEIPT` | core (`three_way_match`) | đã có |
| `UTILITY_OUT_OF_RANGE` | core (`utility_baseline`) | đã có |
| `MST_INACTIVE`, `TAX_RISK_LIST`, `INVOICE_NOT_FOUND_ON_PORTAL`, `OFFICIAL_FRAUD_LIST`, `CROSS_ALERT_HIT` | core (tra cứu chính thức) | đã có |
| `VAT_DEDUCTION_RISK` (phần có quy tắc) | core (`einvoice_portal`, `tax_id_lookup`, `vendor_registry`) | **mới** |
| `OVER_LIMIT`, `LOW_BALANCE` | core (`payment_policy_preview`, `account_balance`) | **mới**; Gate vẫn kiểm lại lúc chi |
| `HIDDEN_INSTRUCTION`, `PAYEE_CHANGE_REQUEST` từ tin nhắn, `PERSONAL_ACCOUNT`, `URGENCY_PRESSURE` | bot (phán đoán, bắt buộc trích nội dung) | đã có; nghi vấn TK không trích dẫn → `PAYEE_VERIFICATION_REQUIRED` |
| `VAT_DEDUCTION_RISK` (phần phán đoán: lệch địa chỉ, tiền đi chỗ khác) | bot, bắt buộc trích chứng từ | mới |

**Rủi ro còn lại, chưa giải:** `price_check` cần bot ghép dòng ↔ `sku`. Bot ghép sai hoặc bỏ dòng thì code không bắt được lệch giá. Hướng xử lý: code tự ghép trước những dòng có mã hàng trên hóa đơn (`MHHDVu`, đã parse thành `item_code`) trùng đúng `sku` trong hợp đồng; bot chỉ ghép phần còn lại. Mã hàng là chữ NCC viết, nên chỉ dùng để ghép, không dùng làm căn cứ kết luận.

## 5. Test và eval
- **Unit (fake LLM):**
  - system prompt có danh mục skill, không có nội dung skill;
  - `load_skill` trả nội dung với skill được phép, trả lỗi với skill lạ, không tính vào ngân sách tool;
  - `skills_used` ghi đúng skill đã nạp;
  - mỗi mã tất định mới: code gắn đúng, và mã bot báo mà không có căn cứ thì bị bỏ.
- **Cassette:** mọi input LLM đổi, nên ghi lại 6 cassette BRD bằng `LLM_MODE=record`. Không đổi key như hiện nay. Đưa script ghi lại vào repo.
- **`make eval`:** chạy agent thật trên các kịch bản sim-world có `expected_severity` / `expected_reason_codes`. Báo đúng/sai theo từng ca và từng bot, kèm skill đã nạp. Thêm ca "đặt ít hơn tháng trước → xanh".

## 6. Thứ tự làm (sau khi duyệt)
1. Lớp kiểm tất định (mục 4). Độc lập với prompt, có test riêng.
2. Contract + DB + seed (`role_md`, metadata skill, `skills_used`).
3. Runtime: ghép prompt 4 lớp, `load_skill`, prefetch theo bot.
4. Viết lại 11 skill theo mục 2; dọn `safety_frame.md` §3b.
5. Ghi lại cassette, `make test`, `make eval`, rồi báo kết quả theo từng kịch bản.
