# Thiết kế tool

Trạng thái: **Đã chốt mức thiết kế (26/11/2026)**.

## 1. Nằm ở đâu

Tool nằm trong **core, module `tools/`**. Code là nguồn sự thật; registry được sinh từ code và đồng bộ vào `control.tools` để cấp quyền và hiển thị.

```python
@tool(id="price_check", provenance="trusted", scope="tenant")
def price_check(inp: PriceCheckIn, ctx: ToolContext) -> PriceCheckOut:
    # code tính đơn giá/đơn vị và so hợp đồng; LLM không tự tính
    ...
```

Mỗi tool gồm: `id`, mô tả cho LLM, schema input/output (contract), `provenance` mặc định của dữ liệu trả về, `scope` (luôn giới hạn trong tenant của job), handler gọi port (`Repo` hoặc adapter sim-world).

## 2. Đường gọi

```
agent-runtime ── GET /internal/tools (Bearer capability token) → định nghĩa các tool có trong token
              ── POST /internal/tools/{id}:invoke (Bearer capability token)
core: kiểm token (tenant, job, bot, tool, hạn) → chạy handler (chỉ-đọc) → lưu tool_calls → trả kết quả
```

Mọi tool trả cùng một dạng:

```yaml
ToolResult:
  data: object                 # theo schema output của tool
  provenance: trusted | untrusted
  evidence_ref: string         # id bản ghi tool_calls, dùng trong Finding.evidence
  error: {code, detail} | null # nguồn dữ liệu lỗi; bot ghi vàng
```

Đặc tả đầy đủ endpoint, danh mục tool kèm nguồn, mức sàn từ output tool: [05-api/internal-api.md](../05-api/internal-api.md).

## 3. Nguyên tắc thiết kế

- **Theo nghiệp vụ, không theo bảng DB.** Có `three_way_match`, `price_check`; không có `query_table`.
- **Tính toán do tool làm.** Đơn giá/đơn vị, chênh lệch %, khoảng bình thường điện nước, tổng tiền: tool trả con số đã tính. Bot chỉ diễn giải.
- **Chỉ-đọc, không ngoại lệ.** Không tool nào ghi DB, gửi tin, hay gọi Gate.
- **Tách số và chữ.** Trường số (do code parse) và trường chữ do người bán viết được trả ở hai phần riêng; phần chữ luôn `untrusted`.
- **Không SQL tự do.** Tool thống kê nhận tham số (khoảng ngày, quán, NCC, nhóm theo); code chạy truy vấn đã viết sẵn.
- **Điều phối không có tool trả chữ untrusted.** `inbox`, `chat_messages`, phần chữ của `invoices` chỉ cấp cho bot chuyên môn.
- **Kết quả gọn.** Trả đúng thứ bot cần cho checklist, kèm `evidence_ref`, không trả nguyên bảng.
- **Không có dữ liệu thì báo lỗi, không trả rỗng.** Tool cần hóa đơn (hoặc NCC) mà không có thì trả `ToolResult.error`, không trả kết quả rỗng nghe như "không có vấn đề" ([internal-api.md §2](../05-api/internal-api.md#2-tool)).

## 4. Danh mục tool v1

| Tool | Dùng bởi | Trả về | Provenance |
|---|---|---|---|
| `invoices` | procurement, accounts-payable, fraud-control, tax | hóa đơn chuẩn hóa: phần số + phần chữ | số: trusted, chữ: untrusted |
| `vendor_contracts` | procurement | mặt hàng, quy cách, đơn giá hợp đồng | trusted |
| `price_check` | procurement | đơn giá/đơn vị trên hóa đơn vs hợp đồng, chênh lệch % (bot chỉ ánh xạ dòng hàng → sku; quy cách lấy từ hợp đồng và do code parse từ hóa đơn) | trusted |
| `official_fraud_list` | fraud-control | TK/SĐT/MST của hóa đơn có trong danh sách chính thức (SIMO) | trusted |
| `price_history` | procurement | giá các lần mua trước | trusted |
| `purchase_orders`, `goods_receipts`, `payables_ledger` | accounts-payable, treasury | chứng từ liên quan | trusted |
| `three_way_match` | accounts-payable | kết quả đối chiếu PO ↔ phiếu nhập ↔ hóa đơn | trusted |
| `inbox`, `chat_messages` | fraud-control | thư/tin nhắn liên quan hóa đơn hoặc NCC. "Liên quan" chỉ theo bằng chứng: thư đã giao hóa đơn này; thư từ email đã đăng ký của NCC hoặc tên miền nhái chứa tên miền đó; số điện thoại đã lưu; hoặc nội dung nêu ký hiệu/số hóa đơn (nguyên token), MST người bán, **tên đầy đủ** NCC (bỏ loại hình) hoặc thương hiệu trong email NCC. Một từ lẻ của tên ("xanh", "việt") không tính (T12a) | **untrusted** |
| `vendor_registry` | fraud-control, tax | NCC, TK đã xác minh, SĐT lưu sẵn | trusted |
| `cross_alerts` | fraud-control | indicator khớp cảnh báo chéo | trusted |
| `einvoice_portal`, `tax_id_lookup`, `tax_risk_list` | tax | kết quả tra cổng HĐĐT (`tthai` 1–6, `ttxly` 0–8, `bhphap`), 10 mã trạng thái MST (`TT 90/2026`: `00`–`10` trừ `08`), có trong DS doanh nghiệp rủi ro | trusted |
| `utility_bills`, `utility_baseline` | branch-operations | hóa đơn điện nước; khoảng bình thường 12 tháng | trusted |
| `momo_revenue` | branch-operations | doanh thu/số giao dịch theo quán, theo tháng | trusted |
| `account_balance`, `spending_limits`, `payment_policy_preview` | treasury | số dư; hạn mức; **chạy thử Gate không tác dụng phụ** | trusted |
| `invoice_search`, `invoice_explain`, `spending_summary`, `vendor_stats`, `price_trend`, `queue_status`, `utility_summary`, `payment_history`, `daily_digest` | chief-accountant (hỏi đáp, báo cáo), bot chuyên môn | thống kê, tra cứu và tổng hợp tình hình ngày bằng truy vấn viết sẵn có tham số; số do code tính | trusted |
| `ask_<bot_id>` | chief-accountant | gọi một bot chuyên môn (sinh tự động từ manifest bot active); trả kết quả có cấu trúc, không có chữ tự do | trusted (đã lọc) |
| `bot_memory` *(lộ trình)* | mọi bot | memory của bot đó trong tenant | theo bản ghi |

`price_check` nhận ánh xạ do bot đề xuất (dòng hàng → sku); quy cách và mọi con số do code lấy/tính. Ánh xạ là việc AI, con số là việc code.

**Đọc quy cách từ chữ trên hóa đơn: tạm thời (v1).** Hiện code dò từ khóa bao bì (`thùng`, `hộp`…) bằng regex và ưu tiên cụm cùng loại bao bì với `pack_spec` của hợp đồng; dòng chỉ ghi "Thùng" không nêu số → không đọc được → `PACK_SIZE_CHANGED`. Cách này chỉ đủ cho bộ dữ liệu demo. **Chưa chốt** phương án tổng quát (bộ đọc quy cách có cấu trúc thay cho regex rải rác, và cách xử lý dòng không nêu số); thảo luận sau khi merge xong PR #8.

## 4a. Quy ước tra cứu thuế (`tax_id_lookup`, `einvoice_portal`, `tax_risk_list`)

Các tool thuế trả đúng tập mã chính thức của Cục Thuế (khớp [sim-world-api.md §5](../05-api/sim-world-api.md#5-tra-cứu-chính-thức) và [internal-api.md §2–§3](../05-api/internal-api.md)). Ánh xạ sang `ReasonCode` **chỉ dùng các mã hiện có tại [agent-runtime.md §5a](agent-runtime.md#5a-danh-mục-mã-lý-do-nguồn-sự-thật)**; không tự thêm mã mới vào v1.

### 1. `tax_id_lookup` — 10 mã trạng thái MST (`TT 90/2026/TT-BTC`, Phụ lục I)

Xác minh từ tệp gốc `1.1.PL1-Trạng thái MST.doc` trong [90-btc.rar (vanban.chinhphu.vn)](https://vanban.chinhphu.vn/?pageid=27160&docid=218839): hệ thống có đúng **10 mã** (`"00"`, `"01"`, `"02"`, `"03"`, `"04"`, `"05"`, `"06"`, `"07"`, `"09"`, `"10"`); **không tồn tại mã trạng thái `"08"`** (`"08"` là `status_reason_code` *"Đã phá sản"* nằm dưới trạng thái `"01"`). Riêng mã `"04"` được ghi trực tiếp là **`"Hết hiệu lực"`** trong Phụ lục I `TT 90/2026/TT-BTC` (không còn mã lý do con).

| `status_code` | Tên trạng thái chính thức | Ánh xạ `ReasonCode` v1 | Ghi chú xử lý |
|---|---|---|---|
| `"00"` | NNT đã được cấp MST / Đang hoạt động | `OK` | Kiểm tra thêm `status_reason_code` (`02` đang hoạt động bình thường) |
| `"01"` | Ngừng hoạt động và đã hoàn thành thủ tục chấm dứt hiệu lực MST | `MST_INACTIVE` (🔴) | Chặn nếu ngày lập HĐ `NLap` sau ngày chấm dứt hiệu lực MST (gồm giải thể `07`, phá sản `08`) |
| `"02"` | Đã chuyển cơ quan thuế quản lý (chờ nơi đến nhận) | `OK` *(hoặc `VAT_DEDUCTION_RISK` 🟡 nếu địa chỉ trên HĐ lệch)* | Ghi chú trong `reason` để kế toán đối chiếu địa chỉ mới |
| `"03"` | Ngừng hoạt động nhưng chưa hoàn thành thủ tục chấm dứt hiệu lực MST | `MST_INACTIVE` (🔴) | Rủi ro hóa đơn đầu vào rất cao |
| `"04"` | **Hết hiệu lực** *(trước đây: HKD/cá nhân KD chưa đủ thông tin ĐKT)* | `VAT_DEDUCTION_RISK` (🟡) | Không dùng cho hồ sơ mới dưới `TT 90/2026`; nếu gặp ở dữ liệu cũ cần xác minh lại tư cách NCC |
| `"05"` | Tạm ngừng hoạt động, kinh doanh | `MST_INACTIVE` (🔴) | Không được xuất HĐ trong kỳ tạm ngừng |
| `"06"` | Không hoạt động tại địa chỉ đã đăng ký ("bỏ địa chỉ") | `MST_INACTIVE` (🔴) | Tín hiệu gian lận/hóa đơn không hợp pháp hàng đầu |
| `"07"` | Chờ làm thủ tục phá sản | `MST_INACTIVE` (🔴) | Chặn chi / rà soát công nợ |
| `"09"` | Chờ xác minh tình trạng hoạt động tại địa chỉ đã đăng ký | `VAT_DEDUCTION_RISK` (🟡) | Cảnh báo sớm nguy cơ chuyển sang `"06"`, cần xác minh NCC |
| `"10"` | MST chờ cập nhật thông tin số định danh cá nhân | `VAT_DEDUCTION_RISK` (🟡) | Áp cho cá nhân/HKD chưa đồng bộ CCCD |

### 2. `einvoice_portal` — Mã cổng HĐĐT (`hoadondientu.gdt.gov.vn`)

Trả `found`, `invoice_status_code` (`tthai` `1`–`6`), `processing_status_code` (`ttxly` `0`–`8`), `illegal_flag` (`bhphap == 1`), `tax_authority_code`, `total_vnd`, `related_invoice`:

| Điều kiện output của `einvoice_portal` | Ánh xạ `ReasonCode` v1 | Ý nghĩa |
|---|---|---|
| `found == true`, `invoice_status_code ∈ {1, 2, 3}`, `processing_status_code ∈ {5, 6, 7, 8}`, `illegal_flag == false` | `OK` | Hóa đơn mới / thay thế / điều chỉnh hợp lệ (đã cấp mã `5`, nhận không mã `6`/`7`, hoặc MTT `8`) |
| `found == false` hoặc `processing_status_code ∈ {2, 4}` | `INVOICE_NOT_FOUND_ON_PORTAL` (🔴) | Không tìm thấy trên cổng, CQT từ chối từng lần (`2`), hoặc không đủ điều kiện cấp mã (`4`) |
| `invoice_status_code ∈ {4, 6}` | `INVOICE_NOT_FOUND_ON_PORTAL` (🔴) | Hóa đơn đã bị thay thế (`4`) hoặc đã bị hủy (`6`) — không còn hiệu lực thanh toán |
| `illegal_flag == true` (`bhphap == 1`) | `TAX_RISK_LIST` (🔴) | Hóa đơn bị CQT gắn cờ `"Bất hợp pháp"` |
| `invoice_status_code == 5` hoặc `processing_status_code ∈ {0, 1, 3}` | `VAT_DEDUCTION_RISK` (🟡) | Đã bị điều chỉnh (`5`, cần kẹp HĐ điều chỉnh `related_invoice`), hoặc CQT mới tiếp nhận/đang kiểm tra cấp mã (`0`, `1`, `3`, chưa hoàn tất) |

### 3. `tax_risk_list`

- `listed == true` → `TAX_RISK_LIST` (🔴, theo bảng mức sàn `agent-runtime.md §5a`).

### Đề xuất chưa áp dụng (không thêm vào `ReasonCode` v1)

Các mã sau có thể giúp phân tách sắc nét hơn nhưng **chưa thêm** vào `agent-runtime.md §5a` để giữ ổn định contract v1 (hiện đang ánh xạ tạm về mã hiện có ở hai bảng trên):
- `MST_VERIFICATION_PENDING` (🟡): tách riêng trạng thái MST `"09"` (chờ xác minh địa chỉ), `"04"`, `"10"`, `"02"` khỏi `VAT_DEDUCTION_RISK`.
- `INVOICE_CANCELLED_OR_REPLACED` (🔴): tách riêng `tthai ∈ {4, 6}` khỏi `INVOICE_NOT_FOUND_ON_PORTAL`.
- `ILLEGAL_INVOICE` (🔴): tách riêng cờ hóa đơn bất hợp pháp `bhphap == 1` khỏi `TAX_RISK_LIST` (cấp doanh nghiệp).
- `INVOICE_PENDING_TAX_CODE` (🟡): tách riêng hóa đơn đang chờ CQT cấp mã (`ttxly ∈ {0, 1, 3}` hoặc hóa đơn `C` có `MCCQT` rỗng) khỏi `VAT_DEDUCTION_RISK`.

## 5. Thêm tool mới

Chỉ đội dev thêm (v1 không cho người dùng cắm tool). Thêm tool = viết handler + schema + test, deploy core; registry tự đồng bộ; bật cho tenant qua `tool_grants`.

## 6. Thống kê hỏi đáp trung thực (T10d3, 29/11/2026)

- **Chi** là tiền thực trả theo **ngày thanh toán tại Việt Nam**, từ hai nguồn có nhãn: Gate (kể cả giải ngân cọc) và công nợ đã trả trước PayMatch (`payables.status = paid`, `paid_at`). Không dùng ngày phát hành; không tính giữ cọc, hoàn tiền, thất bại, hủy hay lệnh đang chạy. Gate lỗi → lỗi tool, không trả tổng rỗng hoặc tổng một phần. Hóa đơn Gate không còn trong core vẫn là tiền đã trả, ghi “Chưa biết nhà cung cấp”.
- `payment_history` và `spending_summary` dùng chung tập khoản chi, chống trùng theo `invoice_id` (Gate ưu tiên trên toàn lịch sử); trả tổng, số hóa đơn đã trả, hai tổng nguồn và `scope_note`. Khi lọc quán/vai quản lý quán, bỏ công nợ cũ không có quán và khoản Gate không xác định được quán, nói rõ trong `scope_note`. Ký hiệu/số chứng từ là thông tin hiển thị; id thanh toán/kênh công nợ cũ có thể null. `vendor_stats.total_vnd` vẫn là giá trị hóa đơn, **không phải tiền đã chi**.
- Chờ duyệt chỉ gồm `pending_approval`; bị khóa được đếm/tính tổng riêng. Hạn gần nhất chỉ trong chờ duyệt. Hạn trả tuần này dùng `due_from`, `due_to`, `unpaid_only`; tổng/count theo trạng thái là toàn bộ kết quả, không phải trang.
- Giá theo tháng: cùng NCC/SKU/đơn vị cơ sở, tái dùng normalization của `price_check`; code tính trung bình/min/max và mọi chênh lệch. Không có lịch sử thì nói chưa có dữ liệu. Không thêm tool id.
- `invoice_explain.findings[].reason_labels` đặt `{code, label}` từ danh mục lý do cạnh đúng Finding của bot mang mã đó.
- Câu trả lời hỏi đáp được core chuyển mã lý do, bot/tool, trạng thái, mức, kênh, mã lỗi thành nhãn tiếng Việt và gỡ id/tag trước khi lưu; kiểm trích dẫn số vẫn chạy. Số chứng từ giữ nguyên. Nhãn action do code cấp. Lỗi trả lời dùng câu tiếng Việt cố định. Đây là bảo vệ bằng code; prompt chỉ hỗ trợ.

**Cần xác nhận tiếp:** công nợ trước PayMatch chưa có quán, nên quản lý quán không được tính phần này; khoản Gate mất hóa đơn cũng bị loại khỏi phạm vi quán vì không xác định được quyền thấy. Cần bổ sung ánh xạ quán cho dữ liệu cũ ở phiên bản sau.

`price_trend.series[].item_name` lấy tên mặt hàng từ hợp đồng (không lấy chữ tự do của hóa đơn); câu trả lời dùng tên này thay SKU. Core chuyển SKU có trong danh mục hợp đồng thành tên khi lưu câu trả lời, để không buộc người dùng đọc mã mặt hàng.

Chống trùng hai nguồn chi: ngoài cùng `invoice_id`, bản công nợ cũ có id cũ nhưng cùng NCC, ký hiệu và số chứng từ chuẩn hóa (`00012` = `12`, theo khóa chứng từ HĐĐT) với hóa đơn đã chi qua Gate cũng bị loại. Gate luôn ưu tiên trước khi lọc ngày, không suy diễn danh tính chứng từ khi thiếu thông tin.

T10d4: Giá theo tháng tái dùng ngưỡng nhiễu làm tròn ≤ 0,01% của `price_check`, cả so hợp đồng lẫn tháng trước. Từ tiếng Anh trùng enum chỉ đổi nhãn khi đứng riêng (ô bảng hoặc trong ngoặc), không đổi tên NCC/mặt hàng hay văn xuôi; chỉ gỡ thẻ XML đúng cú pháp. Chống trùng chi theo hóa đơn dựa vào `uq_ledger_entries_settled_invoice` (cả `settled` và `escrow_released`); v1 không giải ngân từng phần.

## T10d5: điều kiện áp dụng tool

`utility_baseline` chỉ áp dụng cho hóa đơn `utility` có tài khoản điện nước đăng ký
khớp tenant, NCC và quán. Sai loại hoặc thiếu tài khoản → `INVALID_INPUT`; không suy
loại điện nước từ tên người bán không tin cậy, không lấy số lượng hàng hóa làm chỉ số.
Rà soát toàn bộ danh mục: đây là tool duy nhất bắt buộc loại hóa đơn cụ thể.
`utility_bills`, `utility_summary` đọc dữ liệu điện nước đăng ký, không lấy lượng từ
hóa đơn đang gắn; `price_check`, `price_history`, `price_trend` cần dòng/đơn vị và hợp
đồng phù hợp, `three_way_match` cần PO/phiếu nhập, không tự cấm loại hóa đơn.
Các tool còn lại dùng điều kiện hóa đơn/NCC/phạm vi tại internal-api §2.

Giá thống kê dùng đúng `compute_price_check_item` như điều tra. Nếu `base_unit`
là chính bao bì mở đầu `pack_spec` (bao, khay, gói…), giá cơ sở là giá mỗi bao bì,
không chia cho lượng chứa bên trong. Đơn vị dòng phải đọc được quy cách và tương thích với hợp đồng;
`SUG-LIQ-25KG` vẫn chia giá mỗi can cho 25 kg.

T10d5: `price_trend` trả `comparable_count` trên toàn bộ cặp trước khi lọc `series`
và `comparison_note`. Không có cặp nào có hai tháng → “Chưa đủ lịch sử để so sánh”;
câu trả lời thống kê không được kết luận không tăng. Vẫn liệt kê mặt hàng vượt hợp đồng.

T10d6: Khoảng ngày/tháng với dấu gạch ngang được chuẩn hóa thành hai đầu “đến” trước khi kiểm, kể cả trong trích dẫn. Trích dẫn sai bị bỏ; `unverified_values` chỉ ghi giá trị bị thay bằng `[?]` trong nội dung hiển thị. Khi chưa so được giá theo tháng, code nêu `with_history_count` trên `series_count`, chỉ kết luận vượt hợp đồng cho mặt hàng có dữ liệu.

`utility_summary`: `months` chỉ chọn kỳ hiển thị. Mỗi kỳ so với tối đa 12 kỳ trước nó, không chứa kỳ đang xét; trung vị đúng cả khi số mẫu chẵn, khoảng bình thường 0,60× đến `UTILITY_OUTLIER_RATIO`×. `median_amount_vnd` là baseline kỳ mới nhất; `out_of_range_months` chỉ đếm các kỳ so được, `comparable_months` nêu phạm vi. Không có baseline → trung vị và số kỳ bất thường là null, `comparison_note` nêu chưa đủ lịch sử.

T10d6: `queue_status` trả `pending_approval_summary`, `blocked_summary` — hai câu tiếng Việt do code dựng, đi kèm đúng số lượng và tổng tiền từng trạng thái. Khi có hóa đơn chưa có số tiền (ví dụ PDF/ảnh chưa nhập tay), `pending_approval_total_vnd` / `blocked_total_vnd` trả `null`, kèm `*_missing_amount_count` và `*_known_total_vnd`, và câu summary nêu rõ số hóa đơn thiếu số tiền (không giả tổng từng phần là tổng đầy đủ). Khi không có khoản chờ duyệt nhưng có khoản bị chặn, runtime chỉ sửa mệnh đề gọi khoản bị chặn là chờ duyệt, giữ số dư và phần trả lời khác; nêu không có khoản chờ duyệt để so sánh, kèm hai câu có trích dẫn. Chỉ bỏ bảng nguồn hàng chờ có mệnh đề gọi tiền bị chặn là chờ duyệt; giữ bảng đúng.

`utility_baseline` cũng loại kỳ từ tháng phát hành hóa đơn trở đi (thiếu ngày dùng tháng của đồng hồ core); không dùng kỳ đang xét trong lịch sử, kể cả sau khi poller đã ghi reading.

T10d8 — `utility_summary`: `current_month` = Tháng hiện tại theo giờ Việt Nam.; `stores_with_current_data_count` = Số quán có ít nhất một số đo tháng hiện tại.; `stores_without_current_data_count` = Số quán được phép xem không có số đo tháng hiện tại.; `readings_with_current_data_count` = Số bản ghi điện nước tháng hiện tại.; `readings_without_current_data_count` = Số cặp quán và loại điện nước đã đăng ký thiếu số đo tháng hiện tại.; `compared_readings_count` = Số bản ghi tháng hiện tại có lịch sử trước đó để so sánh.; `not_comparable_readings_count` = Số bản ghi tháng hiện tại chưa đủ lịch sử để so sánh. Không dùng thuật ngữ tiếng Anh trong câu hiển thị.

T10d8 — `invoice_search.summary` là câu tiếng Việt do code dựng. Tìm khoản chưa trả đến hạn thành công và rỗng: không có hóa đơn chưa thanh toán đến hạn trong kỳ; `next_due_invoice` là hóa đơn chưa trả gần nhất sau `due_to` (số hóa đơn, số tiền, hạn trả cũng nằm trong câu), giữ phạm vi quán và bộ lọc khác; null nếu không có hoặc truy vấn không cần tìm kỳ tiếp. Chỉ lỗi mới nói chưa có dữ liệu.

`utility_summary.compared_stores_count` đếm quán có ít nhất một bản ghi tháng hiện tại so được; `not_comparable_stores_count` đếm quán có ít nhất một bản ghi tháng hiện tại chưa đủ lịch sử. Hai tập có thể trùng khi quán có nhiều loại điện nước.

V2a — `daily_digest`: tool chỉ-đọc `trusted` cho Kế toán trưởng trả lời câu hỏi "Hôm nay có gì?" / tình hình ngày nghiệp vụ. Toàn bộ số liệu (hóa đơn mới theo nguồn, màu và số tiền, tự chi hôm nay từ Gate, bị chặn kèm nhãn lý do tiếng Việt, chờ duyệt kèm hướng dẫn vai P1 và danh sách `bulk_eligible_invoice_ids` do code chọn theo P2, đến hạn N ngày tới so với số dư ví theo P4, `missing_amount_counts` cho hóa đơn chưa có số tiền và `summary_table_rows` tách rõ `invoice_count` / `total_vnd` / `total_vnd_label`) do code tính dùng chung module với `GET /m/digest`. Lỗi Gate hoặc ví trả `ToolResult.error`, không giả số 0. Với `store_manager`, lọc theo `store_ids` trong token và ẩn số dư ví (`wallet_balance_vnd = null`).

T14: Không thêm tool. `invoices` nhận `purchase_order_id?` để đọc hóa đơn gắn đơn; `payables_ledger` khi có `purchase_order_id` chỉ trả hóa đơn gắn đúng đơn, không lấy công nợ cũ thiếu liên kết. Cả bốn tool (`purchase_orders`, `goods_receipts`, `payables_ledger`, `invoices`) kiểm lại tenant/quán của đơn trước khi đọc. Hỏi đáp gắn đơn thì runtime điền tham số đơn từ session bằng code.

T14 — Dữ kiện hỏi đơn: chỉ session có đơn còn thấy được cấp thêm ba tool trusted `purchase_orders`, `goods_receipts`, `payables_ledger` cho điều phối (vẫn giao với tool_grants). Điều phối đọc trực tiếp trạng thái/lượng nhận và số, ký hiệu, trạng thái hóa đơn liên kết từ sổ công nợ; chuyên viên giữ tool `invoices` có chữ không tin cậy. Không mở quyền này cho điều tra hoặc câu hỏi không gắn đơn; giữ enum FactKey và schema ask bot để replay không đổi.

### Thư/chat có nói về hóa đơn này không (T18b, 01/12)

Khi có hóa đơn trong phạm vi, mỗi `inbox.messages[]` và `chat_messages.threads[]` có thêm `about_this_invoice: bool` do code tính (trusted): true khi thư đã giao hóa đơn này, hoặc nội dung nêu ký hiệu/số hóa đơn, hoặc đúng tổng tiền (`21.000.000`, `21,000,000`, `21000000`, `21 triệu`, `21tr`). Tên, MST, số điện thoại NCC chỉ quyết định thư/chat có được trả về, không chứng minh nó nói về hóa đơn này.

### Sổ công nợ đánh dấu chính hóa đơn đang kiểm (02/12)

Khi có hóa đơn trong phạm vi, mỗi `payables_ledger.entries[]` có thêm `is_this_invoice: bool` do code tính (trusted): true đúng ở dòng là hóa đơn đang điều tra. Sổ luôn chứa cả hóa đơn đang kiểm, nên thiếu cờ này bot từng đọc nhầm chính nó thành "hóa đơn trùng đã thanh toán" (hóa đơn cà phê 00001425 ra đỏ oan).
