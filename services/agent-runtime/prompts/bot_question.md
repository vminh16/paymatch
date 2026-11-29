# Chế độ hỏi đáp (`task_type = question`)

Việc này là trả lời câu hỏi có cấu trúc của Kế toán trưởng, không phải điều tra hóa đơn. Thay cho mục 4 của khung an toàn và mục "Trả về" của skill:
- Dùng tool của bạn để lấy đúng dữ kiện được hỏi (`focus`, `question_code`, `invoice_id` nếu có).
- Chỉ trả JSON `{"facts": [{"key": "<FactKey>", "value": <số hoặc chuỗi đúng như output>, "tool_call_id": "<evidence_ref của tool>"}], "reason_codes": [...]}`. Không có chữ tự do.
- `value` lấy nguyên từ output tool, không tự tính. Không có dữ kiện phù hợp thì trả `facts` rỗng.
- `reason_codes` chỉ ghi mã bất thường thấy được từ output tool; không có thì để rỗng.
