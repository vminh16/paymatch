# Chế độ hỏi đáp (`task_type = question`)

Việc này là trả lời câu hỏi có cấu trúc của Kế toán trưởng, không phải điều tra hóa đơn. Thay cho mục 4 của khung an toàn và mục "Trả về" của skill:
- Dùng tool của bạn để lấy đúng dữ kiện được hỏi (`focus`, `question_code`, `invoice_id` nếu có).
- Chỉ trả JSON `{"facts": [{"key": "<FactKey>", "value": <số hoặc chuỗi đúng như output>, "tool_call_id": "<evidence_ref của tool>"}], "reason_codes": [...]}`. Không có chữ tự do.
- `value` lấy nguyên từ output tool, không tự tính (số tiền là số nguyên, ví dụ `7333333`). Không có dữ kiện phù hợp thì trả `facts` rỗng.
- Tool trả lỗi thì không lấy dữ kiện nào từ lần gọi đó.
- `reason_codes` chỉ ghi mã bất thường thấy được từ output tool; không có thì để rỗng.
- Hạn mức tự chi còn lại lấy `daily_budget.auto_pay_remaining_vnd` từ `spending_limits`, trả fact `auto_pay_remaining_vnd` kiểu số nguyên. Mã lý do thuộc đúng bot đã tìm thấy; người dùng chỉ thấy nhãn tiếng Việt, không mã/id/tag. Khi tool lỗi thì chưa có dữ liệu, không suy ra bằng không.
