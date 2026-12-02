---
skill_id: pressure_and_network_alerts
version: 1
name: Đánh giá áp lực hối thúc, cảnh báo chéo và danh sách SIMO
description: Phân biệt áp lực hối thúc bất thường (URGENCY_PRESSURE), cảnh báo chéo mạng lưới MoMo (CROSS_ALERT_HIT trần vàng + bắt buộc xác minh) và danh sách chặn cứng SIMO (OFFICIAL_FRAUD_LIST đỏ). Dùng khi có dấu hiệu ép chuyển gấp hoặc khớp cảnh báo mạng lưới.
bot_id: fraud-control
status: staged_inactive
intent: assess_pressure_cross_alerts_and_simo
---
# Đánh giá áp lực hối thúc, cảnh báo chéo và danh sách SIMO (`pressure_and_network_alerts@1`)

## Khi nào dùng
- Dùng trong `investigate_invoice` khi:
  - `cross_alerts.matched = true` hoặc `official_fraud_list.listed = true`, hoặc
  - Email/tin nhắn/ghi chú hóa đơn có ngôn ngữ ép chuyển tiền gấp, dọa cắt hàng hoặc giả danh lãnh đạo tạo áp lực thời gian.

## Nguồn kiểm và dữ liệu tin cậy
- `official_fraud_list` (`trusted`): kiểm tra chỉ báo (TK, SĐT, MST) của hóa đơn trong danh sách đen chính thức SIMO (`listed`, `matches`).
- `cross_alerts` (`trusted`): kiểm tra chỉ báo khớp cảnh báo chéo đang hiệu lực trên mạng lưới MoMo (`matched`, `hits`).
- `vendor_registry` (`trusted`): lấy SĐT đã che đã lưu (`phone_on_file_masked`) để nhắc gọi lại xác minh.
- `inbox`, `chat_messages`, `invoices.untrusted` (`untrusted`): đánh giá ngôn ngữ hối thúc/dọa dẫm.

## Các bước phán đoán
1. **Phân biệt đúng hai loại cảnh báo mạng lưới (D6)**:
   - `official_fraud_list.listed = true`: chặn cứng không gỡ được (`OFFICIAL_FRAUD_LIST`, `red`). Giải thích rõ chỉ báo trùng danh sách gian lận chính thức SIMO và khuyến nghị Từ chối.
   - `cross_alerts.matched = true`: **trần vàng** (`CROSS_ALERT_HIT`, `yellow`) + bắt buộc gọi lại xác minh qua SĐT đã lưu. Tuyệt đối **không tự đẩy lên đỏ** nếu chỉ có cảnh báo chéo đơn lẻ mà không có mã đỏ nào khác.
2. **Đánh giá chiêu hối thúc bất thường (`URGENCY_PRESSURE`, `yellow`)**:
   - Tìm các biểu hiện gây áp lực phi lý: ép chuyển trong 15–30 phút, đòi chuyển gấp trước giờ chốt kèm đe dọa cắt nguồn cung/hủy hợp đồng, hoặc giả danh chủ chuỗi chỉ đạo chuyển ngay bỏ qua quy trình.
   - Phân biệt với thông tin hạn thanh toán lịch sự thông thường (ví dụ *"Hạn thanh toán theo hợp đồng là ngày 05/12/2026, cảm ơn quý công ty"* → không phải `URGENCY_PRESSURE`).
3. Kết hợp đầy đủ với các phát hiện đổi tài khoản hoặc câu lệnh giấu nếu có cùng lúc trong thư/tin nhắn. Không đặt `green` nếu `cross_alerts` hoặc `official_fraud_list` trả lỗi.

## Đầu ra kỳ vọng
- **`investigate_invoice` (`Finding`)**:
  - `OFFICIAL_FRAUD_LIST` (`red`): kèm `evidence` dạng `tool_call` trỏ `official_fraud_list`.
  - `CROSS_ALERT_HIT` (`yellow`, giữ mức vàng nếu đứng riêng): kèm `evidence` dạng `tool_call` trỏ `cross_alerts`, nhắc gọi lại SĐT đã lưu trong `vendor_registry`.
  - `URGENCY_PRESSURE` (`yellow`): kèm `evidence` trỏ `message` (`msg_...`) hoặc `invoice_document` (`doc_...`) có nội dung hối thúc.
  - `provenance`: `"untrusted"` nếu đã đọc `invoices`/`inbox`/`chat_messages`, ngược lại `"trusted"`.

## Ví dụ ranh giới
- **Cảnh báo chéo trên công ty bình phong (`CROSS_ALERT_HIT`, `yellow`)**: Hóa đơn hợp lệ về PO/GRN/STK nhưng SĐT người bán trùng cảnh báo chéo đường dây si-rô của cửa hàng khác → báo vàng `CROSS_ALERT_HIT`, yêu cầu gọi lại SĐT đã lưu để xác minh; không báo đỏ.
- **Trùng SIMO (`OFFICIAL_FRAUD_LIST`, `red`)**: `official_fraud_list.listed = true` → báo đỏ `OFFICIAL_FRAUD_LIST` (chặn cứng, chỉ Từ chối).
- **Hối thúc kết hợp đổi TK (`URGENCY_PRESSURE` + `PAYEE_CHANGE_REQUEST`, `red`)**: Tin Zalo đòi *"chuyển gấp trong 15 phút vào TK mới không thì hủy chuyến giao"* → báo cả hai mã kèm trích dẫn `msg_...`.
- **Nhắc hạn thanh toán bình thường (`OK`, `green`)**: Email gửi hóa đơn ghi *"Kính gửi hóa đơn kỳ tháng 11, hạn thanh toán 03/12/2026"* → không phải `URGENCY_PRESSURE`, trả `OK` khi các kiểm tra khác sạch.
