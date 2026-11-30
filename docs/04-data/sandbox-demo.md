# Sandbox demo trên web

Trạng thái: **Tài liệu sandbox lịch sử; màn tiền đã nối backend thật ở T11a (30/11/2026)**. Quyết định: [architecture.md §9](../02-architecture/architecture.md#9-quyết-định-đã-chốt-và-lý-do), dòng "Web demo chạy trên sandbox".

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
| Văn phòng phẩm Hồng Hà, giấy A4 (XML) | 2.203.200đ | 🟢, NCC không nằm trong danh sách tự chi | Nằm ở "Sạch, chờ bạn duyệt": duyệt một chạm hoặc duyệt hàng loạt |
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
| Thống kê chi tiêu (T11a) | Backend tính khoản thực trả theo ngày trả và hai nguồn, chờ duyệt/bị chặn riêng; CSV; nhận xét qua câu hỏi Kế toán trưởng | `GET /m/statistics`, `GET /m/payments`; không tạo report job |
| Chi ngoài hóa đơn (QT-05) | Ghi sổ, không bao giờ chi; tải bảng kê tháng CSV | `POST/GET /m/expense-records` |

16 khoản của sổ chi sandbox chỉ còn phục vụ các thử nghiệm sandbox. Màn tiền không đọc chúng: ví, bảng kê tháng, tóm tắt ngày, thống kê và lịch sử cùng rail panel gọi `/m/*`. Đã xóa dữ liệu và hàm expense/spendingReport sandbox không còn dùng.

## 2b. Console MoMo (`apps/console`)

App riêng, cổng 5174, chạy trên `apps/console/src/sandbox/`: bản giả lập console-api trong trình duyệt, cùng vai (RA, RL, CS, PA), cùng luật maker-checker, `TICKET_REQUIRED`, `access_log` ghi cả lần bị từ chối, `NOT_ON_OFFICIAL_LIST`, `If-Match` cho cấu hình mô hình. Đăng nhập: chọn một trong **2 tài khoản mẫu** (giả SSO): **Vận hành** (`risk_analyst` + `support_agent` + `platform_admin`) làm mọi việc; **Kiểm soát** (`risk_lead`) là người thứ hai duyệt và xem nhật ký truy cập. Khung giao diện: thanh trên có ô tìm theo mã (`/`), menu trái thu gọn được, trang đầu có lối tắt và truy cập nhanh.

| Trang | Vai | Làm gì |
|---|---|---|
| Việc của tôi | mọi vai | Bốn số của mạng lưới; danh sách việc đang chờ người này theo mức gấp (duyệt của người thứ hai → cảnh báo mới → cảnh báo đang xử lý → bot cần xem) |
| Cảnh báo | RA RL | Hàng chờ ngắn bên trái, một cảnh báo giải thích bên phải: dấu hiệu (đã băm), nơi đã thấy (mã cửa hàng ẩn danh), gợi ý bước tiếp, các hành động |
| Case | RA RL | Ghi chú, đề xuất chặn cứng (chỉ khi dấu hiệu có trong DS chính thức), duyệt/từ chối của trưởng nhóm khác, đóng case |
| Cảnh báo chéo | RA RL | Danh sách đã phát; đề xuất gỡ mở case mới kèm đề xuất cần người thứ hai |
| Ngắt khẩn cấp | mọi vai xem, RA RL bật | Bật một người; gỡ: đề xuất rồi trưởng nhóm khác duyệt |
| Tra bằng chứng, Nhật ký truy cập | CS RL; RL PA | Chuỗi giao dịch → hóa đơn → hợp đồng → kết luận bot → tool → người duyệt, PII che; trace dạng thác cho RL |
| Sự cố, Lỗi bot | mọi vai xem; RA RL PA mở và xử lý | Lỗi bot 24 giờ gộp theo bot × tool × loại lỗi, mở trace mẫu, mở sự cố từ một dòng lỗi. Trang sự cố: mức độ, chỉ huy, các bước xử lý theo loại sự cố (nút làm ngay, tự đánh dấu khi đã làm), phạm vi ảnh hưởng, kiểm tra lại hóa đơn trong khung giờ, timeline tự ghi, postmortem và đóng bởi trưởng nhóm khác |
| Đội bot, Cửa hàng và tool, Mô hình và hạn mức | PA (RL xem cửa hàng; mọi vai xem hạn mức) | 7 bot gộp mọi cửa hàng, bot vượt ngưỡng lên đầu; cấp/thu hồi tool theo cửa hàng; sửa cấu hình mô hình |

Kịch bản sẵn: cảnh báo thẻ ảo bị quẹt nơi khác (đã ngắt, chờ duyệt gỡ), cùng SĐT đòi đổi TK ở 3 cửa hàng (gợi ý cảnh báo chéo), TK cá nhân ở 2 cửa hàng, MST trong DS SIMO (case chờ duyệt chặn cứng), bot Thuế quá thời gian và bot Vận hành báo nhầm vượt ngưỡng. Sự cố mẫu: cổng hóa đơn điện tử chậm làm bot Thuế quá thời gian (`sev2`, đang xử lý). Dữ liệu để thử mở sự cố mới: lỗi `guardrail_block` của bot Chống gian lận khi đọc thư có lệnh ẩn, `invalid_output` của Kế toán trưởng.

## 3. Sai lệch đã ghi nhận (chưa tự quyết)

| Mã | Sai lệch | Sandbox đang làm | Cần chốt |
|---|---|---|---|
| D-VAT | BRD §14 ghi số tiền trước VAT (cốc 22,4 tr = 20 × 1.120.000đ); hóa đơn điện tử thanh toán theo tổng gồm VAT | Tổng thanh toán gồm VAT (cốc 24.192.000đ); số trước VAT giữ đúng BRD | Bảng BRD nên ghi rõ trước/sau VAT |
| D-PO-VAT | `PurchaseOrder.total_vnd` không nói có VAT; escrow yêu cầu `amount ≤ PO.total`, nên PO không VAT không đủ cọc cho hóa đơn có VAT | Đơn giá PO gồm VAT | schemas.md §6 cần nói rõ |
| D-F12-DENIED | F12 `denied_by_vendor`: hóa đơn vẫn 🔴 vì tin nhắn đổi TK, không có cách gỡ ngoài từ chối | Ghi nhận từ chối yêu cầu đổi TK, gợi ý từ chối hóa đơn | flows.md F12 thiếu nhánh này |
| D-GR-QTY | Hóa đơn tính nhiều hơn số đã nhận không có mã lý do riêng | Không gắn cờ | Có cần mã kiểu `QUANTITY_ABOVE_RECEIPT` |
| D-MANDATE-MOCK | Mock UI cũ để mandate `ask_first` 20/40 triệu; BRD §14 và QT-01 cần tự chi 30/50 triệu | Mandate v3 `auto_pay` 30/50 triệu, khung 07:00–22:00 | Đã theo BRD |
| D-SYRUP | BRD gọi si-rô là "người bán mới"; F7 cần NCC có trong danh bạ để ghi TK `escrow_only` | Si-rô có trong danh bạ, chưa có TK nào | Luồng thêm NCC (`POST /m/vendors`) chưa có trên UI |
| D-CLOCK | Khung giờ tự chi phụ thuộc giờ thật | Ngày sandbox bắt đầu 10:00 và chạy theo thời gian thật; console cũng vậy, nên mọi thao tác ghi sau các mốc seed buổi sáng | Chỉ cho demo |
| D-NOTIF | Không có `NotificationKind` cho "đã chi" hay "tạm dừng tự chi" | Biên nhận hiện trong hội thoại và khung phải; tạm dừng hiện trong Quy tắc chi tiền | Có cần thêm kind không |
| D-AUDIT | Truy vết dùng thêm nhãn `auto_pay.suspended`, `auto_pay.lifted`, `vendor_verification.callback`, `vendor_verification.rejected`, `mandate.created`, `day.advanced` ngoài catalog events.md | Chỉ là dòng audit của sandbox, không phải sự kiện outbox | Đưa vào events.md nếu core cũng phát |
| D-ESCROW-AUTO | Mandate có thể cho tự chi hóa đơn giải ngân cọc không | Không: giải ngân luôn cần chủ chuỗi duyệt kênh `escrow` | payment-gate.md §3 |
| D-FRAUD-REJECT | **Đã chốt 28/11/2026 (F39)** | Dùng `OTHER` cho lừa đảo; không soạn/trả thư nếu `OTHER` hoặc có mã trong `FRAUD_INDICATOR_REASON_CODES`, kể cả chọn lý do khác hoặc thư đã lưu. `:reject` trả thư null, GET `404 NOT_FOUND`; giữ luồng `indicator.flagged` hiện có | merchant-api.md `:reject` |
| D-LOGOUT | merchant-api không có endpoint thu hồi phiên | Đăng xuất chỉ xóa phiên ở trình duyệt; token còn hạn đến `expires_at` | Có cần `POST /m/auth/session:revoke` |
| D-PREFS | Không có API lưu tùy chọn hiển thị | Lưu trên máy (`localStorage`), đổi máy là mất | Có cần đồng bộ giữa thiết bị |
| D-REPORT | `/m/reports` chạy job và trả `Message` do bot viết | Số liệu do code tính tức thì, không qua bot | Báo cáo số nên do code tính, bot chỉ diễn giải |
| D-ROLES | Vai A và S có quyền hẹp hơn chủ chuỗi | Đã seed kế toán và quản lý Quán 2 để đăng nhập thử, nhưng màn hình chưa giới hạn theo vai: mọi vai thấy như chủ chuỗi | Làm khi cần demo nhiều vai |
| D-CONSOLE-STATE | Console và merchant dùng chung core thật | Hai app là hai origin, mỗi app một sandbox riêng: phát cảnh báo chéo trên console không đổi hóa đơn ở app merchant (bảng điều khiển demo của merchant vẫn đóng vai console) | Hết khi core chạy |
| D-CONSOLE-HEALTH | `/console/bots/{id}/metrics` không có ngưỡng "cần xem" | Ngưỡng hiển thị nạp từ seed console (quá thời gian 5%, sai định dạng 3%, báo nhầm 20%); không tự tắt bot | Có đưa ngưỡng vào `PlatformLimits` hay config không |
| D-FALSE-ALARM | `false_alarm_rate` chưa có định nghĩa | Hiện số từ seed, không giải thích cách tính | Định nghĩa trong agent-lifecycle-and-memory.md |
| D-BOT-OFF | architecture.md §7 ghi quản trị nền tảng "tắt bot"; console-api chỉ cho RA RL bật kill switch (kể cả scope `bot`) | Trang đội bot của PA chỉ hiện trạng thái và dẫn sang trang ngắt khẩn cấp | Có cho PA bật kill switch scope `bot`/`tool` không |
| D-TICKET-FORMAT | console-api chỉ nói "kiểm định dạng mã ticket" | Dạng `CS-yyyymmdd-nnnn` | Chốt định dạng với đội CSKH |
| D-LOGIN | Bản thật đăng nhập qua MoMo ID, PayMatch không nhận mật khẩu | Form số điện thoại + mật khẩu và tài khoản mẫu chỉ là bản giả của MoMo ID trong sandbox | Thay bằng luồng MoMo ID khi `sim` chạy |
| D-CONSOLE-ACCOUNTS | Bản thật mỗi nhân viên một vai theo console-api (RA, RL, CS, PA) | Demo gộp còn 2 tài khoản cho dễ thử. Không gộp xuống 1 vì maker-checker cần người thứ hai; tách theo nghiệp vụ "người làm" và "người kiểm" (kiểm cả nhật ký tra bằng chứng của người làm). Quy tắc vai trong console-api giữ nguyên; test vai đơn lẻ nằm ở `core.test.ts` | Bản thật: CSKH tách khỏi rủi ro và nền tảng (ít quyền nhất) |
| D-INCIDENT | console-api §7 (sự cố agent) mới là đề xuất, chưa có trong contracts | Sandbox console làm đủ §7; phạm vi ảnh hưởng tính từ danh sách lượt điều tra gần đây trong seed console; mức sàn và các bước xử lý theo loại sự cố nạp từ seed | Đội duyệt §7, đưa vào `core-console.yaml` |
| D-INCIDENT-NOTIFY | `incident.recheck_requested` gửi thông báo `incident_recheck` cho cửa hàng | Hai sandbox tách nhau (D-CONSOLE-STATE): app merchant không nhận thông báo này | Hết khi core chạy |
| D-STORE-REPORT | `spending_by_store` cần quán của từng khoản chi | Chưa làm: sổ chi không ghi quán | Gate ledger có nên mang `store_id` |
