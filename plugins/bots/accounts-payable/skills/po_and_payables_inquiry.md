---
skill_id: po_and_payables_inquiry
version: 1
name: Tra cứu thiếu hàng, đơn đặt hàng và công nợ khi hỏi đáp
description: Trả lời câu hỏi có cấu trúc về hóa đơn/đơn đặt hàng còn thiếu gì so với phiếu nhập, số lượng chênh lệch, công nợ mở và hạn thanh toán của NCC. Dùng trong chế độ question.
bot_id: accounts-payable
status: staged_inactive
intent: answer_po_grn_payables_question
---
# Tra cứu thiếu hàng, đơn đặt hàng và công nợ khi hỏi đáp (`po_and_payables_inquiry@1`)

## Khi nào dùng
- Dùng trong job `question` khi Kế toán trưởng gọi `ask_accounts-payable` với `invoice_id` hoặc `purchase_order_id` để hỏi: hóa đơn/đơn nhập còn thiếu phiếu nhập hay thiếu số lượng gì, tổng giá trị PO, tổng công nợ đang mở của NCC, hoặc ngày đến hạn thanh toán.

## Nguồn kiểm và dữ liệu tin cậy
- `three_way_match` (`trusted`, cần có `invoice_id` hợp lệ): lấy trạng thái thiếu phiếu nhập (`missing_goods_receipt`), vượt định mức (`quantity_above_norm`) và độ lệch số lượng dòng hàng.
- `purchase_orders` và `goods_receipts` (`trusted`): đối chiếu tổng tiền PO (`total_vnd`), số lượng đặt và số lượng đã nhận theo đúng quán thuộc quyền người hỏi.
- `payables_ledger` (`trusted`): đọc các khoản công nợ đang mở, số lượng hóa đơn liên kết và ngày đến hạn (`due_on`). Khi câu hỏi gắn `purchase_order_id`, tool tự lọc đúng hóa đơn liên kết đơn đó.
- `invoices` (chỉ lấy trường số `trusted`, không đưa trường chữ `untrusted` vào `BotAnswer.facts`).

## Các bước phán đoán
1. Đọc `focus`, `question_code`, `invoice_id` và `purchase_order_id` trong câu hỏi có cấu trúc.
2. Chỉ gọi các tool đủ trả lời đúng câu hỏi:
   - Hỏi "còn thiếu gì" cho một hóa đơn: gọi `three_way_match` (và `purchase_orders`/`goods_receipts` nếu cần thêm số tổng PO hoặc lượng thực nhận).
   - Hỏi về tiến độ nhận hàng/hóa đơn của một đơn đặt hàng (`purchase_order_id`): gọi `purchase_orders`, `goods_receipts`, `payables_ledger`.
   - Hỏi công nợ mở hoặc hạn trả: gọi `payables_ledger`.
3. Nếu tool trả `error != null` (ví dụ `INVALID_INPUT` vì thiếu hóa đơn/đơn đặt hàng, hoặc `NOT_FOUND` ngoài quyền quán): tuyệt đối không lấy dữ kiện từ lời gọi lỗi và không suy ra số 0.
4. Trích xuất đúng `FactKey` chuẩn với giá trị lấy nguyên từ output tool `trusted`.

## Đầu ra kỳ vọng
- **`question` (`BotAnswer` — chỉ JSON `{facts, reason_codes}`, không văn xuôi tự do)**:
  - `facts`: chỉ dùng các `FactKey` hợp lệ của mảng Công nợ: `invoice_total_vnd`, `po_total_vnd`, `quantity_delta`, `payables_open_vnd`, `invoice_count`, `invoice_due_on`; số tiền giữ nguyên kiểu số nguyên; mọi giá trị khớp nguyên văn output của `tool_call_id`.
  - `reason_codes`: ghi `NO_GOODS_RECEIPT`, `QUANTITY_ABOVE_NORM`, hoặc `DUPLICATE_INVOICE` chỉ khi output tool xác nhận; nếu không có bất thường hoặc chỉ hỏi tra cứu số liệu thì để rỗng `[]`.

## Ví dụ ranh giới
- **Câu hỏi nối tiếp "Hóa đơn sữa đó còn thiếu gì?"**: Có `invoice_id` đã xác minh → gọi `three_way_match`, trả `quantity_delta` (nếu thiếu số lượng) và `reason_codes: ["QUANTITY_ABOVE_NORM"]` hoặc `["NO_GOODS_RECEIPT"]`.
- **Câu hỏi gắn đơn nhập (`purchase_order_id`)**: Người dùng hỏi trạng thái nhận hàng của PO → gọi `purchase_orders`, `goods_receipts`, `payables_ledger`, trả `po_total_vnd`, `invoice_count`, `payables_open_vnd` đúng phạm vi quán của người hỏi.
- **Câu hỏi ngoài chuyên môn**: Hỏi số dư ví hoặc đơn giá hợp đồng → không đoán, trả `facts: []`, `reason_codes: []` để `chief-accountant` định tuyến sang `treasury` hoặc `procurement`.
- **Mất quyền hoặc không có hóa đơn**: Tool trả `NOT_FOUND` / `INVALID_INPUT` → trả `facts: []`, `reason_codes: []`, không bịa số 0.
