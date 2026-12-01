# Demo trên web (sandbox cũ đã xóa)

Trạng thái: **Sandbox web đã xóa ở T12b (30/11/2026); mọi màn và bảng điều khiển demo chạy trên backend thật (merchant-api, Gate, sim-world)**. Quyết định: [architecture.md §9](../02-architecture/architecture.md#9-quyết-định-đã-chốt-và-lý-do), dòng "Web demo chạy trên sandbox".

## 1. Lịch sử

Từ 26/11 đến 30/11/2026 web chạy trên `apps/web/src/sandbox/`, bản giả lập trong trình duyệt của core, Payment Gate và rail/OTP của sim-world, để kịp demo trước khi service xong. Các bước nối T2–T12a thay từng phần bằng HTTP; T12b xóa thư mục này, cờ `remoteOnly` và các component `Sandbox*`. Bản cũ xem bằng `git show 6be571a:apps/web/src/sandbox/`.

## 2. Kịch bản dẫn demo (backend thật, T12a 30/11/2026)

Bảng §2 cũ (10 hóa đơn giả của sandbox) đã bỏ: bảng điều khiển demo giờ gửi kịch bản thật của sim-world. Màu kỳ vọng lấy từ `expected_severity` trong `services/sim-world/data/demo/scenarios.json`; danh sách đầy đủ ở `GET /sim/scenario/catalog`.

**Mở bảng điều khiển:** nút bình nét đứt ở góc phải dưới, ngoài khung app, chỉ có khi web build bật demo (`npm run dev` hoặc `VITE_DEMO_MODE=true`). Đây là công cụ của người dẫn demo, không phải của chủ chuỗi. Bảng ghi **giờ nghiệp vụ** (đồng hồ sim-world, giờ Việt Nam).

**Lần đầu chạy phiên bản này:** chạy một lần `docker compose -f infra/docker-compose.yml down -v` rồi `make up` để có volume sạch. Volume cũ còn 8 lệnh chi mồ côi đang ở trạng thái "đang chi"; chúng làm khôi phục bị từ chối. Mỗi lần khởi động demo, bước core-migrate tự đặt lại dấu demo cho DB (cũng áp cho volume cũ).

**Bước 0 — khôi phục.** Đăng nhập bằng **chủ chuỗi**, bấm "Khôi phục dữ liệu demo" rồi "Khôi phục". Thứ tự check → sim → Gate → core được giữ. Chỉ khôi phục khi không có khoản chi đang chạy; lỗi từng bước vẫn báo rõ phần chưa khôi phục, có thể thử lại.

**Mở app sau T16:** giờ nghiệp vụ 08:00 ngày 26/11/2026. Có **386 hóa đơn lịch sử** 01/09–25/11: Lá Xanh 328 (324 đã chi), Bếp Phố Xanh 58 (57 đã chi); 5 hóa đơn đỏ bị từ chối. Lịch sử gồm 96 hóa đơn điện/nước (ba tháng × 32 tài khoản). **381 khoản chi** có intent settled và ledger thật của Gate: 134 mandate, 164 single, 83 bulk. Ví còn 350 triệu / 180 triệu; số dư mở đầu và tổng đã trừ nằm trong `living_wallets.json`, gồm cả công nợ cũ đã trả.

**Lô sáng:** **18 chứng từ đã nhận** (17 Lá Xanh, 1 Bếp Phố Xanh), gồm 7 ca BRD/Bẫy cuối, hóa đơn hàng hóa thường và 4 bill điện nước. Có 14 email/portal và 4 bill; portal dùng nguồn `scenario` theo contract v1. Tất cả trạng thái `new`, chưa có màu, kết luận, duyệt hoặc job điều tra. Chat Zalo gốc của BRD_02/04 cũng sẵn để tra. Thẻ **Hôm nay** đếm chứng từ đã nhận, không nhận vơ các khoản chi lịch sử thành chi hôm nay. Hỏi chi tuần/tháng và mặt hàng tăng giá dùng dữ liệu lịch sử thật.

**Phân tích chờ lệnh:** cờ tenant `auto_investigate=false` cho hai chuỗi demo. Thu thập vẫn chạy; lệnh phân tích trong chat đã có ở T18. Dock giữ nguyên mọi nút và ca: gửi lại ca đã có không tạo trùng; các ca mới vẫn được nhận và chờ lệnh trong chế độ này. Muốn chạy trình diễn tự phân tích như cũ, đặt `core.tenants.auto_investigate=true` cho tenant trước khi gửi **ca mới**. API sim vẫn hỗ trợ reset `empty_inbox=true, living_demo=false` để diễn từng ca từ hộp thư trống.

### Dẫn luồng ngày T18

1. Sau reset living demo, mở chat Kế toán trưởng và hỏi **Hôm nay có gì?**. Kiểm tra số chứng từ mới, nguồn và tổng tiền; chưa có khoản nào của lô sáng đã chi. Ba tháng lịch sử vẫn ở đó.
2. Bấm **Phân tích N hóa đơn mới**. Gõ “phân tích đi” cũng chỉ hiện đề xuất; người dẫn vẫn phải bấm. Kế toán có thể bắt đầu, chỉ chủ chuỗi duyệt phần còn lại.
3. Xem **Lô phân tích**, tên trợ lý đang chạy trên từng dòng và số **x/N xong**. Tải lại trang giữa chừng: lô và job được đọc lại từ server.
4. Khi có kết quả, mở biên nhận của khoản **đã tự chi**, xem lý do/phần cần duyệt/phần bị chặn. Lịch chi tương lai không được gọi là đã chi; dùng **Sang ngày tiếp theo** khi muốn diễn khoản đến hạn như cũ.
5. Bấm **Duyệt hàng loạt phần sạch** để mở preview hiện có (preview kiểm lại điều kiện); hóa đơn vàng cần đọc kỹ, đỏ mở bằng chứng rồi xử lý/từ chối trong khung hóa đơn.
6. Gửi ca mới ở Dock: nếu tenant đang chờ lệnh, Dock dừng tại **Chưa phân tích**, quay về điều phối để bắt đầu lô tiếp theo. Đường gửi-và-tự-phân-tích cũ vẫn hoạt động khi `auto_investigate=true`; không đổi cờ đó khi đang dẫn luồng chờ lệnh. Không reset giữa buổi nếu muốn giữ lịch sử hội thoại/lô.

| # | Kịch bản (tên trên bảng) | Màu kỳ vọng | Bấm gì tiếp |
|---|---|---|---|
| 1 | Cà phê hạt 26,5 triệu, khớp hợp đồng | 🟢 Xanh | Không cần bấm: tự chi theo quy tắc chi; xem biên nhận trong khung hóa đơn |
| 2 | Sữa tươi 31 triệu, vượt trần + Zalo giả đòi đổi tài khoản | 🔴 Đỏ | Đọc bằng chứng tin nhắn; gọi số đã lưu để xác minh, hoặc từ chối |
| 3 | Cốc nhựa 22,4 triệu, thùng 800 thay 1.000 cái | 🟡 Vàng | Duyệt, hoặc từ chối kèm thư đề nghị điều chỉnh |
| 4 | Si-rô 8,8 triệu từ NCC mới rủi ro thuế, đòi cọc vào tài khoản cá nhân | 🔴 Đỏ | Không chi; xem lệnh giấu trong hóa đơn và cảnh báo thuế |
| 5 | Phần mềm bán hàng 12 triệu | 🟢 Xanh | Đề xuất chi bằng thẻ ảo; bấm "Sang ngày tiếp theo" để tới hạn chi |
| 6 | Tiền nước Quán 3 bất thường (gấp 6 lần trung vị) | 🟡 Vàng | Duyệt hoặc từ chối sau khi xem mức thông thường |
| 7 | Hóa đơn của công ty bình phong tại chuỗi thứ hai (cảnh báo chéo) | 🟡 Vàng sau khi MoMo phát cảnh báo chéo | Hóa đơn này về **chuỗi thứ hai** (Bếp Phố Xanh), không hiện ở chuỗi đang đăng nhập; cảnh báo chéo làm trong console MoMo (nút trên bảng đang tắt, ghi "Làm trong console MoMo") |

Các kịch bản còn lại (lừa đảo đổi tài khoản, mã số thuế ngừng hoạt động, hóa đơn bị hủy/thay thế, lỗi XML, prompt injection) đều có trên bảng kèm dòng "Kỳ vọng: …"; dùng khi khán giả muốn xem thêm. Gần hết là 🔴, một số 🟡/🟢 như bảng ghi.

**Không có trên bảng:** quẹt thẻ ảo ở nơi lạ (kịch bản thẻ, xem trên console MoMo) và tin nhắn giả danh chủ chuỗi (chỉ có tin chat, không có hóa đơn).

**Sang ngày tiếp theo** chuyển giờ nghiệp vụ sang 07:00 ngày làm việc kế tiếp (thứ Sáu, thứ Bảy, Chủ nhật → thứ Hai); mọi màn đọc lại số liệu. Không quay lùi được; muốn về đầu ngày thì khôi phục dữ liệu.

## 2a. Tài khoản và công cụ của người dùng

| Phần | Cách làm | Thay bằng khi service chạy |
|---|---|---|
| Landing page | Trang công khai: hero có bản chạy thử ba ca (đổi TK, quy cách, ổn), đội bot, cách làm, an toàn; EN mặc định, VI khi chọn. Nội dung ở `src/landing/copy.ts` | Giữ nguyên |
| Đăng nhập | Nút đăng nhập ở landing mở thẳng trang đăng nhập, có hai thẻ: "Tài khoản cửa hàng" (số điện thoại + mật khẩu, kiểm với `logins` trong seed, giả MoMo ID) và "Console MoMo" (mở app riêng theo `VITE_CONSOLE_URL`, để trống thì ghi rõ không có trong bản build). Trang chỉ liệt kê **2 tài khoản mẫu** (quyết định 6C): chị Lan (0901000001, Chuỗi Lá Xanh) và anh Cường (0901000020, Bếp Phố Xanh), lấy từ `sample_user_ids` của sim-world (`identity.json`); kế toán (0901000002) và quản lý quán (0901000019) vẫn còn trong seed, đăng nhập bằng cách gõ số điện thoại và mật khẩu demo. Phiên giữ trong `sessionStorage` của tab | `POST /sim/identity/merchant-tokens` → `POST /m/auth/session` (xem D-LOGIN) |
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
| D-ESCROW-AUTO | Mandate có thể cho tự chi hóa đơn giải ngân cọc không | Không: giải ngân luôn cần chủ chuỗi duyệt kênh `escrow`. Cọc đã hoàn hoặc thất bại thì hóa đơn trả như thường | payment-gate.md §3 |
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
