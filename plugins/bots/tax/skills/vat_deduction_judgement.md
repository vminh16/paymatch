---
skill_id: vat_deduction_judgement
version: 1
name: Đánh giá rủi ro khấu trừ VAT đầu vào theo dữ kiện đã kiểm
description: Xét các dấu hiệu rủi ro khấu trừ VAT (VAT_DEDUCTION_RISK) từ dữ kiện đã kiểm như thiếu TK công ty verified trên hóa đơn giá trị cao, MST 02/04/09/10, HĐ bị điều chỉnh/điều chỉnh giảm hoặc chờ cấp mã CQT, không báo oan vì chưa chi.
bot_id: tax
status: staged_inactive
intent: judge_vat_deduction_risk
---
# Đánh giá rủi ro khấu trừ VAT đầu vào theo dữ kiện đã kiểm (`vat_deduction_judgement@1`)

## Khi nào dùng
- Dùng trong `investigate_invoice` khi:
  - Hóa đơn đạt ngưỡng thanh toán không dùng tiền mặt theo quy định hiện hành (`NĐ 181/2025`, `total_vnd >= 5.000.000 đ`) và `vendor_registry` không có tài khoản `verified` hoặc `invoice_account_match` là `not_in_registry` / `escrow_only`,
  - `tax_id_lookup.status_code` là `"02"`, `"04"`, `"09"`, hoặc `"10"`,
  - `einvoice_portal` báo `invoice_status_code = 5` (đã bị điều chỉnh) hoặc `processing_status_code ∈ {0, 1, 3}` (đang chờ cấp mã), hoặc
  - Hóa đơn là hóa đơn điều chỉnh giảm / tổng tiền ≤ 0 cần kẹp chứng từ gốc.

## Nguồn kiểm và dữ liệu tin cậy
- `invoices` (`total_vnd`, `related_invoice`, `tax_authority_code` `trusted`; `untrusted.seller_address`, `untrusted.seller_bank_account` `untrusted`).
- `vendor_registry` (`trusted`): danh sách tài khoản `verified`/`escrow_only` và `invoice_account_match`.
- `einvoice_portal` (`trusted`): `invoice_status_code`, `processing_status_code`, `related_invoice`.
- `tax_id_lookup` (`trusted`): `status_code` và thông tin cơ quan thuế/địa chỉ quản lý nếu có.

## Các bước phán đoán
1. **Kiểm tra độ phủ trước khi kết luận**: cần có kết quả không lỗi của `invoices`, `vendor_registry`, `einvoice_portal` và `tax_id_lookup`. Nếu thiếu công cụ hoặc có lỗi, không đặt `green`.
2. **Xét yếu tố kênh thanh toán không dùng tiền mặt (NĐ 181/2025)**:
   - Chi qua PayMatch vào tài khoản doanh nghiệp đã xác minh (`verified`) của người bán là thanh toán không dùng tiền mặt, nên **tuyệt đối không** gắn `VAT_DEDUCTION_RISK` chỉ vì "chưa chi nên chưa có chứng từ thanh toán".
   - Đồng thời, **không khẳng định trọn gói** rằng chỉ riêng việc trả qua PayMatch đã tự đủ toàn bộ điều kiện khấu trừ VAT; luôn kiểm đủ các yếu tố cổng HĐĐT, trạng thái MST, danh sách rủi ro và thông tin tài khoản người bán.
   - Gắn `VAT_DEDUCTION_RISK` về đích thanh toán khi hóa đơn đạt ngưỡng `total_vnd >= 5.000.000 đ` mà `vendor_registry` không có tài khoản `verified` nào của NCC, hoặc `vendor_registry.invoice_account_match` là `not_in_registry` / `escrow_only`.
3. **Xét tình huống biên về trạng thái MST**:
   - `status_code ∈ {"04", "09", "10"}` → gắn `VAT_DEDUCTION_RISK` (`yellow`), nêu rõ lý do cần xác minh tư cách NCC.
   - `status_code = "02"` (đã chuyển cơ quan thuế quản lý): nếu đối chiếu thấy địa chỉ trên hóa đơn lệch với thông tin quản lý mới → gắn `VAT_DEDUCTION_RISK` (`yellow`) và trích dẫn chứng từ; nếu địa chỉ khớp và các kiểm tra khác sạch, ghi chú để kế toán theo dõi và giữ `OK`.
4. **Xét tình huống hóa đơn điều chỉnh và chờ cấp mã**:
   - `processing_status_code ∈ {0, 1, 3}` (hoặc hóa đơn có mã CQT nhưng đang chờ cấp mã trên cổng) → gắn `VAT_DEDUCTION_RISK` (`yellow`), khuyên chờ CQT hoàn tất cấp mã trước khi chi.
   - `invoice_status_code = 5` (hóa đơn đã bị điều chỉnh) hoặc hóa đơn điều chỉnh giảm (`total_vnd <= 0`) → gắn `VAT_DEDUCTION_RISK` (`yellow`), nêu rõ cần kẹp cùng `related_invoice` và không chi cho khoản tổng ≤ 0.
5. Không tự sáng tạo thêm điều kiện khấu trừ VAT mới ngoài quy ước đã duyệt.

## Đầu ra kỳ vọng
- **`investigate_invoice` (`Finding`)**:
  - `VAT_DEDUCTION_RISK` (`yellow`, hoặc kết hợp cùng mã đỏ như `TAX_RISK_LIST` nếu cả hai cùng xuất hiện) kèm `evidence` trỏ về `tool_call` của `vendor_registry`, `einvoice_portal`, `tax_id_lookup` hoặc `invoice_document` (`doc_...`).
  - `OK` (`green`) chỉ khi đủ độ phủ kiểm tra và không phát hiện rủi ro VAT nào trên các dữ kiện đã kiểm.
  - `provenance`: `"untrusted"` khi đã đọc `invoices`.

## Ví dụ ranh giới
- **Hóa đơn ≥ 5tr vào TK đã xác minh (`OK`, `green`)**: Hóa đơn cà phê 26,5tr (hay phần mềm POS 12tr không chịu thuế) có MST `00`, cổng HĐĐT hợp lệ, không thuộc danh sách rủi ro và `invoice_account_match = matches_verified` (hoặc `not_on_invoice` với NCC có TK `verified`) → trả `OK`, **không** báo oan `VAT_DEDUCTION_RISK` vì chưa chi.
- **NCC mới không có TK công ty verified (`VAT_DEDUCTION_RISK` + `TAX_RISK_LIST`, `red`)**: Hóa đơn si-rô 8,8tr từ NCC mới chưa có tài khoản `verified` và nằm trong danh sách rủi ro thuế → gắn cả `TAX_RISK_LIST` và `VAT_DEDUCTION_RISK`.
- **Hóa đơn điều chỉnh giảm (`VAT_DEDUCTION_RISK`, `yellow`)**: Hóa đơn tổng `-1.620.000 đ` tham chiếu hóa đơn trước → gắn `VAT_DEDUCTION_RISK`, nhắc kẹp hóa đơn gốc và không chi.
- **Hóa đơn có mã nhưng `MCCQT` trống, cổng báo đang xử lý (`VAT_DEDUCTION_RISK`, `yellow`)**: `processing_status_code ∈ {0, 1, 3}` → gắn `VAT_DEDUCTION_RISK`, chờ CQT cấp mã xong.
