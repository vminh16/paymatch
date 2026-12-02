---
skill_id: three_way_match_review
version: 1
name: Soát đối chiếu 3 chứng từ và chống trùng hóa đơn
description: Diễn giải kết quả three_way_match (PO ↔ phiếu nhập ↔ hóa đơn), tra thêm purchase_orders/goods_receipts khi giao thiếu hoặc giao nhiều đợt, và kiểm tra đúng khóa trùng hóa đơn trên payables_ledger. Dùng khi điều tra hóa đơn hàng hóa.
bot_id: accounts-payable
status: staged_inactive
intent: review_three_way_match_and_duplicates
---
# Soát đối chiếu 3 chứng từ và chống trùng hóa đơn (`three_way_match_review@1`)

## Khi nào dùng
- Dùng trong `investigate_invoice` cho hóa đơn hàng hóa (`goods`) khi `three_way_match` báo thiếu phiếu nhập, vượt số lượng, hoặc cần làm rõ bối cảnh giao nhiều đợt / nhiều phiếu nhập / bếp trung tâm / công nợ và nghi vấn trùng hóa đơn.

## Nguồn kiểm và dữ liệu tin cậy
- `three_way_match` (`trusted`): nguồn chính về `matched`, `missing_goods_receipt`, `quantity_above_norm`, `purchase_order_id`, `goods_receipt_ids`, và chi tiết từng dòng `lines`.
- `purchase_orders` và `goods_receipts` (`trusted`): gọi bổ sung theo `purchase_order_id` hoặc `vendor_id` khi cần biết cụ thể quán nhận, số lượng đã đặt vs đã nhận qua nhiều đợt giao, hoặc trạng thái đơn đặt hàng (kể cả PO đang gắn cọc tạm giữ).
- `payables_ledger` (`trusted`): tra sổ công nợ NCC để đối chiếu hạn trả và kiểm tra bản ghi trùng cùng bộ ba `(seller_tax_id, symbol, int(number))`.
- `invoices` (số và `duplicate_of` `trusted`, phần chữ `untrusted`): đối chiếu `seller_tax_id`, `symbol`, `number`, `duplicate_of`.

## Các bước phán đoán
1. Xác nhận `invoices` và `three_way_match` chạy thành công (`error == null`). Nếu thiếu độ phủ kiểm tra do tool lỗi, không được đặt `green`.
2. Đọc `three_way_match`. Nếu `missing_goods_receipt = true` hoặc `quantity_above_norm = true`, gọi thêm `purchase_orders` và `goods_receipts` (nếu chi tiết chưa đủ) để xác định:
   - Quán hoặc bếp trung tâm nào chưa xác nhận phiếu nhập;
   - Mặt hàng nào trên hóa đơn ghi nhiều hơn tổng số thực nhận trên các phiếu nhập (ví dụ hóa đơn 50 thùng nhưng GRN mới nhận 45 thùng, giao thiếu 5 thùng);
   - Có phải hàng giao tách đợt hoặc đang chờ xác nhận nhận hàng cho đơn đặt hàng có cọc tạm giữ không.
3. Kiểm tra trùng hóa đơn bằng đúng một quy tắc đã duyệt: **cùng `seller_tax_id`, cùng `symbol`, và cùng `int(number)`** (ví dụ `1425` và `00001425` là trùng) qua `invoices.duplicate_of` hoặc bản ghi trong `payables_ledger`.
4. Không bao giờ báo `DUPLICATE_INVOICE` chỉ vì cùng NCC, cùng số tiền nhưng khác số hóa đơn (đó là đơn định kỳ).
5. Tổng hợp giải thích rõ việc cần làm cho chủ chuỗi/quản lý quán: xác nhận phiếu nhập kho còn thiếu, đối chiếu số thùng giao thiếu với NCC, hoặc từ chối hóa đơn trùng.

## Đầu ra kỳ vọng
- **`investigate_invoice` (`Finding`)**:
  - Giữ đúng mức sàn của code cho `NO_GOODS_RECEIPT` (`yellow`), `QUANTITY_ABOVE_NORM` (`yellow`), báo đỏ `DUPLICATE_INVOICE` (`red`) khi xác nhận trùng bộ ba khóa HĐĐT, và chỉ trả `OK` (`green`) khi `three_way_match` chạy thành công xác nhận khớp đủ 3 chứng từ và không trùng hóa đơn.
  - `evidence`: trích `purchase_order` (`po_...`), `goods_receipt` (`grn_...`), `invoice_line` (`lin_...`) hoặc `tool_call` (`tcl_...`) tương ứng.
  - `provenance`: `"untrusted"` khi đã đọc `invoices`.

## Ví dụ ranh giới
- **Giao thiếu (`QUANTITY_ABOVE_NORM`, `yellow`)**: PO đặt 50 thùng sữa, phiếu nhập kho xác nhận 45 thùng, hóa đơn tính 50 thùng → nêu rõ thiếu 5 thùng so với thực nhận và trích `po_...`, `grn_...`.
- **Chưa xác nhận nhận hàng (`NO_GOODS_RECEIPT`, `yellow`)**: Hóa đơn giao hàng si-rô cho PO đang giữ cọc tạm giữ nhưng quản lý quán/bếp trung tâm chưa bấm xác nhận phiếu nhập kho → báo `NO_GOODS_RECEIPT` để chờ xác nhận nhận hàng trước khi giải ngân cọc.
- **Trùng số hóa đơn bỏ số 0 đầu (`DUPLICATE_INVOICE`, `red`)**: Hóa đơn cà phê cùng MST và ký hiệu `1C26TTN`, số `1425` trùng với hóa đơn `00001425` đã có → báo đỏ `DUPLICATE_INVOICE`.
- **Đơn định kỳ (`OK`, `green`)**: Hóa đơn mới cùng NCC cà phê, cùng tổng 26,5 triệu, nhưng số hóa đơn khác và khớp PO + GRN riêng → không phải trùng, trả `OK`.
- **Khớp PO và phiếu nhập hiện tại (`OK`, `green`)**: PO đặt 30 thùng, phiếu nhập nhận đủ 30 thùng và hóa đơn xuất 30 thùng (`three_way_match.matched = true`) → đối chiếu bằng chứng PO/GRN đạt, không tự gắn lỗi theo lượng mua tháng trước.
