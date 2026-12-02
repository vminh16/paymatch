---
skill_id: payment_scheduling
version: 1
name: Kiểm tra ngân quỹ, hạn mức và đề xuất lịch/kênh chi
description: Đọc số dư ví, hạn mức tự chi từ cấu hình/công cụ và kết quả chạy thử Payment Gate (payment_policy_preview), gắn OVER_LIMIT hoặc LOW_BALANCE khi vượt ngưỡng, và đề xuất proposed_channel cùng proposed_pay_on cho từng hóa đơn.
bot_id: treasury
status: staged_inactive
intent: evaluate_budget_and_propose_payment_plan
---
# Kiểm tra ngân quỹ, hạn mức và đề xuất lịch/kênh chi (`payment_scheduling@1`)

## Khi nào dùng
- Dùng trong `investigate_invoice` cho mọi hóa đơn (`goods`, `software`, `utility`) để đánh giá khả năng thanh toán, hạn mức tự chi theo cấu hình hiện hành và đề xuất kênh cùng ngày dự kiến chi.

## Nguồn kiểm và dữ liệu tin cậy
- `account_balance` (`trusted`): số dư khả dụng (`balance_vnd`) và thời điểm kiểm (`as_of`).
- `spending_limits` (`trusted`): ủy quyền tự chi hiện hành (`mandate`), trần nền tảng (`platform_limits`: `auto_pay_per_invoice_vnd`, `auto_pay_per_day_vnd`), và `daily_budget` (gồm `auto_pay_remaining_vnd` do code tính).
- `payment_policy_preview` (`trusted`): chạy thử chính sách Payment Gate không tác dụng phụ (`decision`, `allowed_methods`, `amount_vnd`, `channel`, `reasons`).
- `payables_ledger` (`trusted`): gọi bổ sung khi cần ngày đến hạn (`due_on`) và các khoản sắp đến hạn khác để chọn `proposed_pay_on`.
- `purchase_orders`, `goods_receipts` (`trusted`): gọi bổ sung khi đề xuất kênh `escrow` cho NCC mới để kiểm tra PO/phiếu nhập liên kết.

## Các bước phán đoán
1. Xác nhận cả ba công cụ nền (`account_balance`, `spending_limits`, `payment_policy_preview`) chạy thành công không lỗi. Nếu thiếu bất kỳ dữ kiện nào do lỗi tool, tuyệt đối không đặt `green` (`CUSTOM`, `yellow`).
2. Đọc ngưỡng hạn mức trực tiếp từ `spending_limits` và `payment_policy_preview` (không tự ghi cứng hay áp đặt con số trần khác với cấu hình công cụ trả về):
   - Kiểm tra `LOW_BALANCE`: nếu `account_balance.balance_vnd < payment_policy_preview.amount_vnd` → gắn `LOW_BALANCE` (`yellow`).
   - Kiểm tra `OVER_LIMIT`: nếu `payment_policy_preview.reasons` chứa `ABOVE_PER_INVOICE_LIMIT` hoặc `ABOVE_DAILY_LIMIT`, hoặc `amount_vnd` vượt hạn mức hiệu lực `min(mandate.limits, platform_limits)` / ngân sách tự chi còn lại trong ngày (`daily_budget.auto_pay_remaining_vnd`) → gắn `OVER_LIMIT` (`yellow`).
   - Phân biệt rõ: `decision = REQUIRE_APPROVAL` mà **không** có `ABOVE_PER_INVOICE_LIMIT` / `ABOVE_DAILY_LIMIT` và đủ số dư là luồng duyệt bình thường của PayMatch → trả `OK` (`green`).
3. Xác định `proposed_channel` theo `payment_policy_preview.channel`:
   - `virtual_card` cho phần mềm định kỳ;
   - `escrow` cho NCC mới chỉ có tài khoản `escrow_only` gắn với PO;
   - `bank_transfer` cho chuyển khoản thông thường vào tài khoản `verified`.
4. Xác định `proposed_pay_on` (`YYYY-MM-DD`, hoặc `null`):
   - Nếu cần ngày đến hạn hoặc kiểm soát dòng tiền nhiều khoản gần hạn, tra `payables_ledger`.
   - Ưu tiên xếp ngày đúng hạn trả hoặc ngày làm việc phù hợp theo dòng tiền; không đề xuất trả sớm khi không cần thiết; để `null` nếu hóa đơn đang bị từ chối điều kiện chi (`DENY`) hoặc cọc `escrow` chưa có PO/phiếu nhập sẵn sàng.
5. Giữ nghiêm nguyên tắc **một hóa đơn = một giao dịch**: không đề xuất gộp nhiều hóa đơn vào một lệnh chi.
6. Nếu `amount_vnd <= 0` (hóa đơn điều chỉnh giảm/0 đồng): không xếp lịch chi (`proposed_pay_on = null`, `proposed_channel = null`), giải thích ngắn gọn là không phát sinh thanh toán.

## Đầu ra kỳ vọng
- **`investigate_invoice` (`Finding`)**:
  - `severity_reported`: `"yellow"` khi có `OVER_LIMIT` hoặc `LOW_BALANCE`; `"green"` với `reason_codes = ["OK"]` khi đủ độ phủ kiểm tra, đủ số dư và trong hạn mức hiện hành. Không bao giờ báo đỏ.
  - `proposed_channel`: `"bank_transfer" | "virtual_card" | "escrow" | null`.
  - `proposed_pay_on`: `"YYYY-MM-DD" | null`.
  - `evidence`: trích `tool_call` của `payment_policy_preview`, `spending_limits`, `account_balance` (và `purchase_order`/`goods_receipt` nếu đã tra).
  - `provenance`: `"trusted"`.

## Ví dụ ranh giới
- **Vượt trần mỗi hóa đơn (`OVER_LIMIT`, `yellow`)**: `payment_policy_preview.reasons` trả `ABOVE_PER_INVOICE_LIMIT` (hóa đơn vượt trần tự chi mỗi hóa đơn trong `spending_limits`) dù ví đủ số dư → báo vàng `OVER_LIMIT`, đề xuất `bank_transfer` và ngày chi theo `due_on`.
- **Vượt trần ngày (`OVER_LIMIT`, `yellow`)**: Khoản hóa đơn làm vượt ngân sách tự chi còn lại trong ngày (`ABOVE_DAILY_LIMIT` theo `spending_limits`) → báo vàng `OVER_LIMIT` để Chủ chuỗi duyệt.
- **Phần mềm POS (`OK`, `green`, `virtual_card`)**: Đủ số dư, trong hạn mức theo `spending_limits`, `payment_policy_preview.channel = "virtual_card"` → trả `OK`, `proposed_channel = "virtual_card"`.
- **NCC chưa trong danh sách tự chi (`OK`, `green`)**: `payment_policy_preview.decision = REQUIRE_APPROVAL`, `reasons` không chứa vượt hạn mức, số dư đủ → trả xanh `OK`, không báo vàng oan.
- **NCC mới cần cọc (`OK`, `green`, `escrow`)**: Gate preview trả `channel = "escrow"` → Thủ quỹ chỉ ghi nhận nếu duyệt thì dùng kênh `escrow` gắn PO (`proposed_channel = "escrow"`, `proposed_pay_on = null`), không đánh giá gian lận hay thuế.
