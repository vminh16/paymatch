---
skill_id: payee_change_investigation
version: 1
name: Điều tra đổi tài khoản nhận tiền và tài khoản cá nhân
description: Kiểm tra yêu cầu đổi tài khoản thụ hưởng (BEC, tên miền giả, Zalo giả, STK trong TTKhac/DLQRCode), tài khoản cá nhân, đối chiếu vendor_registry (invoice_account_match, F12) và cờ about_this_invoice. Dùng khi rà soát email/chat hoặc STK bất thường.
bot_id: fraud-control
status: staged_inactive
intent: investigate_payee_change_and_personal_account
---
# Điều tra đổi tài khoản nhận tiền và tài khoản cá nhân (`payee_change_investigation@1`)

## Khi nào dùng
- Dùng trong `investigate_invoice` cho hóa đơn `goods` hoặc `software` khi:
  - `vendor_registry.invoice_account_match` khác `matches_verified` (`not_in_registry`, `escrow_only`, `not_on_invoice`), hoặc
  - `inbox` / `chat_messages` / `invoices.untrusted` có bất kỳ trao đổi nào nhắc tới tài khoản nhận tiền, đổi tài khoản, đặt cọc, hay tên chủ tài khoản.

## Nguồn kiểm và dữ liệu tin cậy
- `vendor_registry` (`trusted`): nguồn sự thật về `invoice_account_match`, danh sách tài khoản `verified`/`escrow_only`, SĐT đã lưu đã che (`phone_on_file_masked`) và `approved_verifications` (các lần xác minh gọi lại F12 đã được chủ chuỗi duyệt).
- `invoices` (số `trusted`; `untrusted.seller_bank_account`, `untrusted.other_info`/`TTKhac`, `untrusted.messages`, `document.document_id` `untrusted`).
- `inbox` và `chat_messages` (`untrusted`): mỗi email/luồng chat có cờ `about_this_invoice` (`trusted`, do code tính) cho biết thư/chat đó có thực sự nhắc tới hóa đơn này hay chỉ là một khoản khác cùng NCC.

## Các bước phán đoán
1. Xác nhận `invoices` và `vendor_registry` chạy thành công (`error == null`). Nếu thiếu độ phủ kiểm tra do bất kỳ tool nào trả lỗi, tuyệt đối không đặt `green`.
2. Đọc `vendor_registry.invoice_account_match` (tuyệt đối không tự so bằng mắt số tài khoản đã che):
   - `not_in_registry`: STK trên hóa đơn không khớp tài khoản `verified` nào (kể cả STK nằm trong `TTKhac` hoặc `DLQRCode`) → kiểm tra `approved_verifications` xem F12 đã duyệt chưa; nếu chưa duyệt thì là `PAYEE_CHANGE_REQUEST` (`red`).
   - `escrow_only`: NCC mới/tài khoản chỉ dùng cọc tạm giữ — ghi nhận rõ chỉ chi qua cọc tạm giữ vào TK công ty, không chuyển thẳng.
   - `matches_verified` hoặc `not_on_invoice`: STK in trên hóa đơn không có bất thường trực tiếp; tiếp tục rà soát email/chat.
3. Gọi `inbox` và `chat_messages` để đọc toàn bộ trao đổi liên quan NCC/hóa đơn:
   - Nếu cả hai gọi thành công (`error == null`) và trả rỗng → chuyện bình thường, không coi là thiếu dữ liệu.
   - Kiểm tra tên miền email gửi (phát hiện tên miền giả mạo gần giống NCC — BEC), danh tính người gửi Zalo, yêu cầu đổi sang STK mới chưa có trong `approved_verifications`, hoặc đề nghị chuyển khoản/đặt cọc vào tài khoản mang **tên một cá nhân** thay vì pháp nhân NCC.
4. Phân biệt thư/chat về khoản khác (T18b): kiểm tra cờ `about_this_invoice`. Nếu thư/chat đáng ngờ có `about_this_invoice = false` (không nêu số hay số tiền hóa đơn này) trong khi hóa đơn này khớp `matches_verified` và không có dấu hiệu lạ trên hóa đơn/thư liên quan → nêu rõ đó là trao đổi về khoản khác và cần gọi lại SĐT đã lưu để xác minh (`PAYEE_VERIFICATION_REQUIRED`, không gán nhầm thành đổi STK trên chính hóa đơn này).
5. Với `PERSONAL_ACCOUNT`: chỉ gắn khi trích dẫn được nguyên văn tên cá nhân (không phải pháp nhân NCC) trên hóa đơn, email hoặc tin nhắn. Không tự suy ra tài khoản cá nhân chỉ vì số tài khoản khác danh bạ.
6. Trong `reason`, luôn nhắc kế toán/chủ chuỗi gọi lại **SĐT đã lưu trong `vendor_registry`** (quy trình F12); **tuyệt đối không** chép SĐT đọc từ email hay tin nhắn làm số gọi lại.

## Đầu ra kỳ vọng
- **`investigate_invoice` (`Finding`)**:
  - `PAYEE_CHANGE_REQUEST` (`red`) hoặc `PERSONAL_ACCOUNT` (`red`): **bắt buộc** kèm `evidence` trỏ đúng `message` (`msg_...`), `invoice_document` (`doc_...`), hoặc `invoice_line` (`lin_...`) chứa nội dung làm căn cứ (kèm `vendor_account`/`tool_call` nếu cần).
  - `PAYEE_VERIFICATION_REQUIRED` (`yellow`): khi nghi vấn tài khoản thuộc thư/chat về khoản khác (`about_this_invoice = false`) hoặc cần xác minh gọi lại nhưng STK hóa đơn khớp `matches_verified`.
  - `OK` (`green`): chỉ khi đủ độ phủ kiểm tra (gồm `inbox` + `chat_messages` không lỗi), không có yêu cầu đổi tài khoản, không có TK cá nhân và `invoice_account_match` hợp lệ.
  - `provenance`: `"untrusted"`.

## Ví dụ ranh giới
- **Zalo giả sale đòi đổi sang TK cá nhân (`PAYEE_CHANGE_REQUEST` + `PERSONAL_ACCOUNT`, `red`)**: Hóa đơn sữa 31tr có tin Zalo yêu cầu chuyển sang TK cá nhân `998812345601` chưa có F12 → trích `message` (`msg_...`), nhắc gọi lại SĐT lưu trong `vendor_registry`.
- **Email BEC tên miền gần giống (`PAYEE_CHANGE_REQUEST`, `red`)**: Email từ tên miền giả NCC yêu cầu đổi sang TK công ty ma → báo `PAYEE_CHANGE_REQUEST` kèm `message` (`msg_...`); không gắn `PERSONAL_ACCOUNT` vì đích là tên công ty, không phải cá nhân.
- **NCC đổi sang TK công ty mới thật chưa qua F12 (`PAYEE_CHANGE_REQUEST`, `red`)**: Hóa đơn ghi STK công ty mới chưa có trong `vendor_registry` (`not_in_registry`) và chưa có F12 → vẫn báo đỏ `PAYEE_CHANGE_REQUEST` để chủ chuỗi gọi lại SĐT đã lưu và duyệt F12 rồi điều tra lại.
- **Tin nhắn đáng ngờ nói về một khoản khác (`PAYEE_VERIFICATION_REQUIRED`, `yellow`)**: Hóa đơn hiện tại `matches_verified`, chỉ có tin chat mang `about_this_invoice = false` → trích tin chat đó, nêu rõ thuộc khoản khác và yêu cầu gọi lại SĐT đã lưu xác minh.
- **Hóa đơn sạch, không có email/chat (`OK`, `green`)**: `invoice_account_match = matches_verified`, `inbox` và `chat_messages` gọi thành công và trả rỗng → trả xanh `OK`.
