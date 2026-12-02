---
skill_id: no_contract_pricing
version: 1
name: Tham chiếu giá khi thiếu hợp đồng khung
description: Xử lý hóa đơn của NCC mới hoặc dòng hàng chưa có trong hợp đồng khung active bằng cách tra price_history để cung cấp ngữ cảnh tham khảo mà không tự kết luận sai giá. Dùng khi không có hợp đồng hoặc có dòng ngoài hợp đồng.
bot_id: procurement
status: staged_inactive
intent: reference_price_without_contract
---
# Tham chiếu giá khi thiếu hợp đồng khung (`no_contract_pricing@1`)

## Khi nào dùng
- Dùng khi `vendor_contracts` chạy thành công nhưng trả danh sách hợp đồng `active` rỗng (ví dụ NCC mới chưa ký hợp đồng khung) hoặc hóa đơn có dòng hàng không thuộc danh mục `ContractItem` đang hiệu lực.
- Dùng trong `question` khi người dùng hỏi lịch sử giá của một `sku` đã biết.

## Nguồn kiểm và dữ liệu tin cậy
- `vendor_contracts` (`trusted`): xác nhận rõ không có hợp đồng `active` hoặc không có `sku` tương ứng (khác hoàn toàn với lỗi công cụ).
- `invoices` (số `trusted`, tên hàng `untrusted`): đọc thông tin dòng hàng cần tham chiếu.
- `price_history` (`trusted`): lịch sử đơn giá mua các lần trước theo `sku` (tối đa 12 tháng), chỉ dùng làm **tham chiếu ngữ cảnh**.

## Các bước phán đoán
1. Xác nhận `invoices` và `vendor_contracts` đều chạy thành công (`error == null`) nhưng không có hợp đồng `active` (hoặc dòng hàng không thuộc hợp đồng hiện hành). Nếu bất kỳ tool nào trả `error != null` hoặc thiếu dữ liệu hóa đơn, tuyệt đối không trả `green` — áp quy tắc lỗi = vàng (`CUSTOM`).
2. Nếu dòng hàng tương ứng với một `sku` đã biết trong lịch sử mua hàng, gọi `price_history(sku=...)` để lấy mức giá tham chiếu gần đây; nếu là hàng hoàn toàn mới chưa có `sku`, không bịa `sku` để gọi tool gây lỗi.
3. Nêu rõ trong `reason`: NCC/dòng hàng chưa có hợp đồng khung để đối chiếu đơn giá cố định, kèm thông tin tham khảo từ `price_history` nếu có.
4. Không gắn `PRICE_ABOVE_CONTRACT` hay `PACK_SIZE_CHANGED` khi không có hợp đồng khung để so (việc cảnh báo NCC mới `UNKNOWN_VENDOR` do khâu `ingest` xử lý, gian lận/thuế do các bot tương ứng xử lý).

## Đầu ra kỳ vọng
- **`investigate_invoice` (`Finding`)**:
  - Khi `invoices` và `vendor_contracts` chạy thành công không lỗi, không có dòng nào khác vi phạm hợp đồng: trả `severity_reported = "green"`, `reason_codes = ["OK"]`, `reason` ghi rõ "NCC/mặt hàng chưa có hợp đồng khung hiệu lực để đối chiếu giá" (kèm mức giá tham chiếu nếu đã tra `price_history`).
  - `evidence`: trích `tool_call` của `vendor_contracts` (và `price_history` nếu đã gọi).
  - `provenance`: `"untrusted"` nếu đã đọc trường chữ từ `invoices`.
- **`question` (`BotAnswer`)**:
  - Trả các `facts` lấy nguyên từ output `price_history` nếu có; nếu không có dữ liệu lịch sử thì trả `facts` rỗng, không suy đoán.

## Ví dụ ranh giới
- **NCC mới chưa có hợp đồng (`OK` ở vai Thu mua)**: Hóa đơn si-rô 8,8 triệu của NCC mới (`vendor_contracts` trả thành công `contracts: []`) → Thu mua ghi rõ "NCC mới chưa có hợp đồng khung", trả `OK` (rủi ro NCC mới, TK cá nhân, câu lệnh giấu, thuế đã có `ingest`, `fraud-control`, `tax` xử lý).
- **Lỗi công cụ không được đặt xanh (`CUSTOM`, `yellow`)**: `vendor_contracts` trả `error != null` hoặc timeout → tuyệt đối không coi là "chưa có hợp đồng", phải giữ vàng `CUSTOM`.
- **Hóa đơn hỗn hợp**: Dòng 1 thuộc hợp đồng khung và vượt giá → gọi `price_check` theo `contract_line_mapping@1` để báo `PRICE_ABOVE_CONTRACT`; dòng 2 là hàng mới ngoài hợp đồng → ghi chú riêng ở `reason` là chưa có trong hợp đồng khung, không bịa `sku`.
