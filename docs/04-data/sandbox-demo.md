# Sandbox demo trên web

Trạng thái: **Đang dùng cho demo (26/11/2026)**. Quyết định: [architecture.md §9](../02-architecture/architecture.md#9-quyết-định-đã-chốt-và-lý-do), dòng "Web demo chạy trên sandbox".

## 1. Là gì

`apps/web/src/sandbox/` là bản giả lập chạy trong trình duyệt của `core` (merchant-api + core-worker), Payment Gate và phần rail/định danh của `sim-world`. Nó dùng đúng tên endpoint, trạng thái hóa đơn, mã lý do, `GateReason`, sự kiện và luồng trong [flows.md](../02-architecture/flows.md), [payment-gate.md](../02-architecture/payment-gate.md), [merchant-api.md](../05-api/merchant-api.md). Mỗi nút trên UI là một chuyển trạng thái thật trong sandbox; không có nút trang trí.

| Phần | File | Thay bằng khi service chạy |
|---|---|---|
| Ingest XML (QĐ 1271), kiểm tổng, chống trùng | `xml.ts`, `core.ts#ingest` | `POST /m/invoices` |
| Bot điều tra (giả, xác định, như Replay) | `investigate.ts` | job `investigate_invoice` của agent-runtime |
| Sàn mức theo mã lý do, cách gỡ đỏ | `reasons.ts` | `paymatch_contracts` |
| Payment Gate: 3 lớp luật, approval gắn intent_hash | `gate.ts` | `POST /gate/evaluate`, `/gate/intents` |
| Step-up OTP | `core.ts#stepUpChallenge` | `POST /sim/identity/step-up-challenges` |
| Worker: hoàn tất job, xếp lịch, chi, giải ngân | `core.ts#tick` | core-worker + Gate |
| Dữ liệu một chuỗi (BRD §14) | `seed.ts` | `services/sim-world/data/` |

Ranh giới vẫn giữ: bot giả chỉ đọc và trả Finding; màu do code gộp; chỉ Gate tạo lệnh chi; approval do người duyệt có step-up; Gate kiểm lại lúc chi.

## 2. Kịch bản (BRD §14, ngày 26/11/2026)

| Hóa đơn | Tổng (gồm VAT) | Kết quả điều tra | Cách xử lý trên UI |
|---|---|---|---|
| Rau sạch Đà Lạt Xanh | 8.400.000đ | 🟢 | Đã tự chi 07:05 theo mandate |
| Cà phê Đất Đỏ (tải mẫu XML) | 28.620.000đ | 🟢 | Tự chi ngay sau điều tra |
| Sữa Đồng Xanh | 33.480.000đ | 🔴 đổi TK qua Zalo, hối thúc; vượt hạn mức | F12: gọi số lưu sẵn → xác thực đổi TK → điều tra lại → 🟡 → duyệt |
| Bao bì Minh Phát (cốc) | 24.192.000đ | 🟡 thùng 800 thay 1.000 cái, +21,7% | Duyệt, hoặc từ chối kèm thư điều chỉnh |
| Si-rô Hương Việt | 8.424.000đ | 🔴 TK cá nhân, câu lệnh giấu, rủi ro thuế, chưa nhận hàng | F7: ghi nhận TK công ty `escrow_only` → đặt cọc → quán nhận hàng → duyệt giải ngân |
| Phần mềm Bán Hàng Nhanh | 12.000.000đ | 🟢 | Tự chi bằng thẻ ảo ngày 27/11 |
| Tiền nước Quán 3 | 4.200.000đ | 🟡 80 m³, gấp ~6 lần trung vị 13 m³ | Duyệt hoặc từ chối |
| Đá viên, Văn phòng phẩm (PDF) | 1.600.000đ, 850.500đ | 🟡 không có XML | Duyệt hàng loạt (mandate cho phép ≤ 2 triệu) |
| Bánh mì Hạnh Phúc | 6.696.000đ | 🟢, đã xếp lịch 02/12 | Nút "MoMo phát cảnh báo chéo" kéo về chờ duyệt, bắt buộc ghi kết quả gọi |

Bảng điều khiển demo (nút bình nét đứt ở góc phải dưới, ngoài khung app, chỉ có khi `DEMO_MODE`): cảnh báo chéo (đóng vai console MoMo), sang ngày tiếp theo (tóm tắt cuối ngày, chi khoản đến hạn, hoàn cọc quá hạn), khôi phục dữ liệu. Đây là công cụ của người điều khiển demo, không phải của chủ chuỗi. Mã OTP của môi trường thử hiện ngay dưới ô nhập.

## 2a. Tài khoản và công cụ của người dùng

| Phần | Cách làm | Thay bằng khi service chạy |
|---|---|---|
| Landing page | Trang công khai: hero có bản chạy thử ba ca (đổi TK, quy cách, ổn), đội bot, cách làm, an toàn; EN mặc định, VI khi chọn. Nội dung ở `src/landing/copy.ts` | Giữ nguyên |
| Đăng nhập | Nút đăng nhập ở landing mở thẳng trang đăng nhập, có hai thẻ: "Tài khoản cửa hàng" (số điện thoại + mật khẩu, kiểm với `logins` trong seed, giả MoMo ID) và "Console MoMo" (mở app riêng theo `VITE_CONSOLE_URL`, để trống thì ghi rõ không có trong bản build). Ba tài khoản mẫu (chủ chuỗi, kế toán, quản lý Quán 2) hiện sẵn số điện thoại/mật khẩu, bấm là vào. Phiên giữ trong `sessionStorage` của tab | `POST /sim/identity/merchant-tokens` → `POST /m/auth/session` (xem D-LOGIN) |
| Đăng xuất | Xóa phiên phía trình duyệt, xóa cache dữ liệu | Giữ nguyên (xem D-LOGOUT) |
| Cài đặt | Chủ đề sáng/tối/theo máy, màu nhấn, ảnh đại diện (chữ cái, biểu tượng, màu, ảnh ≤ 1 MB); lưu `localStorage` theo từng người dùng | Giữ nguyên (D-PREFS) |
| Thống kê chi tiêu | Đã chi theo ngày và theo NCC, tiền bị chặn trước khi chi, chờ duyệt, giá khác hợp đồng; tải sổ chi CSV | `POST /m/reports` (`spending_by_vendor`, `price_changes`) |
| Chi ngoài hóa đơn (QT-05) | Ghi sổ, không bao giờ chi; tải bảng kê tháng CSV | `POST/GET /m/expense-records` |

Sổ chi có thêm 16 khoản đã chi trong tháng 11 (trước ngày demo) để thống kê có số liệu; các khoản này không gắn hóa đơn nên không mở được truy vết.

## 3. Sai lệch đã ghi nhận (chưa tự quyết)

| Mã | Sai lệch | Sandbox đang làm | Cần chốt |
|---|---|---|---|
| D-VAT | BRD §14 ghi số tiền trước VAT (cốc 22,4 tr = 20 × 1.120.000đ); hóa đơn điện tử thanh toán theo tổng gồm VAT | Tổng thanh toán gồm VAT (cốc 24.192.000đ); số trước VAT giữ đúng BRD | Bảng BRD nên ghi rõ trước/sau VAT |
| D-PO-VAT | `PurchaseOrder.total_vnd` không nói có VAT; escrow yêu cầu `amount ≤ PO.total`, nên PO không VAT không đủ cọc cho hóa đơn có VAT | Đơn giá PO gồm VAT | schemas.md §6 cần nói rõ |
| D-F12-DENIED | F12 `denied_by_vendor`: hóa đơn vẫn 🔴 vì tin nhắn đổi TK, không có cách gỡ ngoài từ chối | Ghi nhận từ chối yêu cầu đổi TK, gợi ý từ chối hóa đơn | flows.md F12 thiếu nhánh này |
| D-GR-QTY | Hóa đơn tính nhiều hơn số đã nhận không có mã lý do riêng | Không gắn cờ | Có cần mã kiểu `QUANTITY_ABOVE_RECEIPT` |
| D-MANDATE-MOCK | Mock UI cũ để mandate `ask_first` 20/40 triệu; BRD §14 và QT-01 cần tự chi 30/50 triệu | Mandate v3 `auto_pay` 30/50 triệu, khung 07:00–22:00 | Đã theo BRD |
| D-SYRUP | BRD gọi si-rô là "người bán mới"; F7 cần NCC có trong danh bạ để ghi TK `escrow_only` | Si-rô có trong danh bạ, chưa có TK nào | Luồng thêm NCC (`POST /m/vendors`) chưa có trên UI |
| D-CLOCK | Khung giờ tự chi phụ thuộc giờ thật | Ngày sandbox bắt đầu 10:00 và chạy theo thời gian thật | Chỉ cho demo |
| D-NOTIF | Không có `NotificationKind` cho "đã chi" hay "tạm dừng tự chi" | Biên nhận hiện trong hội thoại và khung phải; tạm dừng hiện trong Quy tắc chi tiền | Có cần thêm kind không |
| D-AUDIT | Truy vết dùng thêm nhãn `auto_pay.suspended`, `auto_pay.lifted`, `vendor_verification.callback`, `vendor_verification.rejected`, `mandate.created`, `day.advanced` ngoài catalog events.md | Chỉ là dòng audit của sandbox, không phải sự kiện outbox | Đưa vào events.md nếu core cũng phát |
| D-ESCROW-AUTO | Mandate có thể cho tự chi hóa đơn giải ngân cọc không | Không: giải ngân luôn cần chủ chuỗi duyệt kênh `escrow` | payment-gate.md §3 |
| D-FRAUD-REJECT | `:reject` không có mã lý do cho lừa đảo | Dùng `OTHER`, không soạn thư cho người bán, ghi `indicator.flagged` | merchant-api.md `:reject` |
| D-LOGOUT | merchant-api không có endpoint thu hồi phiên | Đăng xuất chỉ xóa phiên ở trình duyệt; token còn hạn đến `expires_at` | Có cần `POST /m/auth/session:revoke` |
| D-PREFS | Không có API lưu tùy chọn hiển thị | Lưu trên máy (`localStorage`), đổi máy là mất | Có cần đồng bộ giữa thiết bị |
| D-REPORT | `/m/reports` chạy job và trả `Message` do bot viết | Số liệu do code tính tức thì, không qua bot | Báo cáo số nên do code tính, bot chỉ diễn giải |
| D-ROLES | Vai A và S có quyền hẹp hơn chủ chuỗi | Đã seed kế toán và quản lý Quán 2 để đăng nhập thử, nhưng màn hình chưa giới hạn theo vai: mọi vai thấy như chủ chuỗi | Làm khi cần demo nhiều vai |
| D-LOGIN | Bản thật đăng nhập qua MoMo ID, PayMatch không nhận mật khẩu | Form số điện thoại + mật khẩu và tài khoản mẫu chỉ là bản giả của MoMo ID trong sandbox | Thay bằng luồng MoMo ID khi `sim` chạy |
| D-STORE-REPORT | `spending_by_store` cần quán của từng khoản chi | Chưa làm: sổ chi không ghi quán | Gate ledger có nên mang `store_id` |
