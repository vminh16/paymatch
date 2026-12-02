---
skill_id: liquidity_and_limits_inquiry
version: 1
name: Tra cứu số dư, hạn mức tự chi và lịch hạn trả khi hỏi đáp
description: Trả lời câu hỏi có cấu trúc về số dư ví khả dụng, hạn mức tự chi đã dùng/còn lại (auto_pay_remaining_vnd), kết quả xem trước kênh chi và hạn trả công nợ. Dùng trong chế độ question.
bot_id: treasury
status: staged_inactive
intent: answer_liquidity_and_limits_question
---
# Tra cứu số dư, hạn mức tự chi và lịch hạn trả khi hỏi đáp (`liquidity_and_limits_inquiry@1`)

## Khi nào dùng
- Dùng trong job `question` khi Kế toán trưởng gọi `ask_treasury` để lấy số dư ví hiện tại, hạn mức tự chi theo hóa đơn/ngày từ cấu hình, hạn mức tự chi còn lại trong ngày, kênh chi xem trước cho một hóa đơn, hoặc hạn trả công nợ.

## Nguồn kiểm và dữ liệu tin cậy
- `account_balance` (`trusted`): `balance_vnd`.
- `spending_limits` (`trusted`): `daily_budget.auto_pay_used_vnd`, `daily_budget.auto_pay_limit_vnd`, `daily_budget.auto_pay_remaining_vnd` (luôn đọc trực tiếp số code đã tính, **không tự trừ**).
- `payment_policy_preview` (`trusted`, chỉ gọi khi câu hỏi gắn `invoice_id` hợp lệ): `decision`, `channel`, `reasons`, `amount_vnd`.
- `payables_ledger` (`trusted`, cần `invoice_id`, `vendor_id` hoặc `purchase_order_id`): hạn trả `due_on` và số công nợ mở.

## Các bước phán đoán
1. Đọc `focus`, `question_code`, `invoice_id` trong câu hỏi có cấu trúc để chỉ gọi đúng các tool cần thiết:
   - Hỏi số dư ví: gọi `account_balance`.
   - Hỏi hạn mức tự chi hôm nay / còn lại bao nhiêu: gọi `spending_limits` và lấy thẳng `daily_budget.auto_pay_remaining_vnd`.
   - Hỏi kênh chi hoặc điều kiện chi của một hóa đơn cụ thể (khi có `invoice_id`): gọi `payment_policy_preview` (và `account_balance`/`spending_limits` nếu cần đối chiếu).
   - Hỏi hạn trả/công nợ: gọi `payables_ledger`.
2. Nếu tool trả `error != null` (ví dụ `account_balance` bị lỗi hoặc `payment_policy_preview` trả `INVALID_INPUT` vì không có `invoice_id`, hoặc quản lý quán không được xem số dư): không lấy dữ kiện từ lời gọi lỗi và không trả số 0.
3. Trả về đúng các `FactKey` chuẩn, giữ nguyên kiểu số nguyên cho số tiền.

## Đầu ra kỳ vọng
- **`question` (`BotAnswer` — chỉ JSON `{facts, reason_codes}`, không văn xuôi tự do)**:
  - `facts`: chỉ dùng các `FactKey` hợp lệ của Thủ quỹ: `wallet_balance_vnd`, `auto_pay_used_vnd`, `auto_pay_limit_vnd`, `auto_pay_remaining_vnd`, `gate_decision`, `gate_channel`, `invoice_due_on`, `payables_open_vnd`.
  - `reason_codes`: ghi `OVER_LIMIT` hoặc `LOW_BALANCE` chỉ khi output tool xác nhận rõ cho hóa đơn được hỏi; nếu chỉ tra cứu số dư/hạn mức chung thì để rỗng `[]`.

## Ví dụ ranh giới
- **Hỏi hạn mức còn lại hôm nay**: Gọi `spending_limits`, trả `auto_pay_used_vnd`, `auto_pay_limit_vnd`, `auto_pay_remaining_vnd` nguyên từ `daily_budget` (không tự tính `limit - used`).
- **Hỏi số dư ví khi hàng chờ duyệt = 0**: Vẫn gọi `account_balance` và trả `wallet_balance_vnd` đầy đủ để Kế toán trưởng giải thích số dư hiện có và nêu không có khoản chờ duyệt để so.
- **Hỏi không gắn hóa đơn**: Không gọi `payment_policy_preview` khi `invoice_id` vắng mặt để tránh `INVALID_INPUT`.
- **Câu hỏi ngoài chuyên môn**: Hỏi lý do hóa đơn bị báo lệch giá hay sai MST → trả `facts: []`, `reason_codes: []` để `chief-accountant` định tuyến sang bot phù hợp.
