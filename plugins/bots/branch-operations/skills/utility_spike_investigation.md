---
skill_id: utility_spike_investigation
version: 1
name: Điều tra bất thường điện nước theo nền 12 tháng và doanh thu
description: Đối chiếu hóa đơn điện nước với nền tiêu thụ 12 tháng và doanh thu MoMo từng chi nhánh để phân biệt bán đông với rò rỉ nước, hỏng thiết bị hoặc sai công tơ. Dùng cho hóa đơn utility hoặc câu hỏi vận hành quán.
bot_id: branch-operations
status: staged_inactive
intent: investigate_utility_anomaly
---
# Điều tra bất thường điện nước theo nền 12 tháng và doanh thu (`utility_spike_investigation@1`)

## Khi nào dùng
- Dùng trong `investigate_invoice` cho hóa đơn điện/nước (`invoice_type = utility`) của các quán và bếp trung tâm, đặc biệt khi `utility_baseline.out_of_range = true` hoặc mức dùng biến động đáng kể.
- Dùng trong `question` khi Kế toán trưởng hỏi số liệu tiêu thụ điện nước, mức trung vị 12 tháng, tỷ lệ so với trung vị hoặc doanh thu cùng kỳ của một quán.

## Nguồn kiểm và dữ liệu tin cậy
- `utility_baseline` (`trusted`): code đã tính `median_usage`, `normal_min_usage`, `normal_max_usage`, `median_amount_vnd`, `current_usage`, `current_amount_vnd`, `ratio_to_median`, `out_of_range`, `reading_ids` trên tối đa 12 kỳ trước kỳ đang xét (không chứa kỳ đang xét).
- `utility_bills` (`trusted`): danh sách các kỳ điện/nước của chi nhánh (`reading_id`, `store_id`, `utility_type`, `billing_period`, `total_usage`, `usage_unit`, `total_vnd`).
- `momo_revenue` (`trusted`): doanh thu QR MoMo (`revenue_vnd`) và số giao dịch (`transaction_count`) theo `store_id` và `month` (`YYYY-MM`).

## Các bước phán đoán
1. Xác nhận `utility_bills` và `utility_baseline` chạy thành công không lỗi và có đủ nền so sánh cho chi nhánh/kỳ hiện tại. Nếu tool trả `error != null` hoặc thiếu nền so sánh hợp lệ, **không** đặt `green` (`OK`).
2. Đọc kết quả `utility_baseline` và `utility_bills`: xác định `store_id`, `utility_type`, `billing_period`, `out_of_range` và `ratio_to_median`.
3. Nếu `out_of_range = true` (hoặc tăng rõ rệt so với trung vị), gọi `momo_revenue` cho đúng `store_id` ở kỳ `billing_period` hiện tại và kỳ tháng liền trước để so sánh mức độ hoạt động kinh doanh:
   - Tiêu thụ tăng gấp nhiều lần trong khi doanh thu và số giao dịch gần như không tăng (hoặc giảm) → nghi ngờ rò rỉ nước, hỏng thiết bị điện/máy lạnh hoặc sai chỉ số công tơ; khuyến nghị quản lý quán kiểm tra hiện trường trước khi duyệt chi.
   - Doanh thu và số giao dịch tăng mạnh tương ứng → nêu rõ đây có thể do quán bán đông/cao điểm, nhưng **vẫn giữ nguyên mức vàng `UTILITY_OUT_OF_RANGE`** để chủ chuỗi xem và duyệt.
4. Nếu tiêu thụ thấp hơn mức trung vị, có đủ nền so sánh và `out_of_range = false`: ghi nhận mức dùng bình thường, không coi dùng ít hơn là bất thường.

## Đầu ra kỳ vọng
- **`investigate_invoice` (`Finding`)**:
  - `out_of_range = true` → `severity_reported = "yellow"`, `reason_codes = ["UTILITY_OUT_OF_RANGE"]`, nêu đủ số đo kỳ này, mức trung vị, gấp bao nhiêu lần, và so sánh doanh thu/số giao dịch.
  - `out_of_range = false`, có đủ nền so sánh và không lỗi tool → `severity_reported = "green"`, `reason_codes = ["OK"]`.
  - `evidence`: trích `utility_reading` (`urd_...`) và `tool_call` (`tcl_...`) của `utility_baseline` / `momo_revenue`.
  - `provenance`: `"trusted"`. Không bao giờ báo đỏ.
- **`question` (`BotAnswer`)**:
  - Trả các `facts` lấy nguyên từ output trusted (`utility_amount_vnd`, `utility_median_vnd`, `utility_ratio_to_median`, `store_revenue_vnd`) và `reason_codes: ["UTILITY_OUT_OF_RANGE"]` chỉ khi `out_of_range = true`.

## Ví dụ ranh giới
- **Rò rỉ nước Quán 3 (`UTILITY_OUT_OF_RANGE`, `yellow`)**: Nước tháng 11/2026 là 144 m³ (4.214.333 đ), gấp ~6 lần trung vị 12 tháng, trong khi `momo_revenue` Quán 3 tháng 11 không tăng tương ứng → báo vàng `UTILITY_OUT_OF_RANGE`, khuyến nghị kiểm tra đường ống và công tơ nước.
- **Quán bán đông nhưng vẫn vượt ngưỡng (`UTILITY_OUT_OF_RANGE`, `yellow`)**: Điện tăng 2,5× trung vị (`out_of_range = true`), doanh thu MoMo cũng tăng 2× → **vẫn báo vàng `UTILITY_OUT_OF_RANGE`**, giải thích nguyên nhân nhiều khả năng do tăng khách để chủ chuỗi dễ duyệt.
- **Điện bậc thang hợp lệ (`OK`, `green`)**: Hóa đơn điện EVN không có đơn giá cố định ở từng dòng nhưng `utility_baseline` có đủ nền so sánh và `out_of_range = false` → trả xanh `OK`.
- **Thiếu dữ liệu nền hoặc lỗi tool (`yellow`, không `green`)**: `utility_baseline` trả `error != null` (như `INVALID_INPUT` do chưa đăng ký tài khoản điện nước) → không bao giờ đặt `green`, giữ vàng `CUSTOM` nêu rõ lỗi.
