<!-- Bản sao baseline ghi ngày 28/11/2026. Ảnh và video không nằm trong repo; cách tạo lại: xem README.md mục 5. -->
# Baseline apps/web trên sandbox (28/11/2026)

Nguồn: báo cáo của subagent Sonnet (bản rút gọn). Spec: `apps/web/e2e/baseline-01..10-*.spec.ts` (42 test, PASS với `--workers=1`).
Ảnh: Ảnh (97) và video (42) chỉ có trên máy chủ dự án.
Chạy: `cd apps/web && npx playwright test baseline- --workers=1` tại commit 78ecefb.

## Kỳ vọng nghiệp vụ đã assert (sandbox)

- **F1 Đăng nhập 3 vai:** cả 3 vào được. Reload giữ phiên, đăng xuất xóa phiên, sai mật khẩu báo lỗi.
- **F2 Bảng §2:**
  - Rau: xanh, Đã chi 8.400.000.
  - Bánh mì: xanh, xếp lịch 02/12, 6.696.000.
  - Phần mềm: xanh, xếp lịch 27/11, 12.000.000.
  - Sữa: đỏ, Bị khóa, 33.480.000.
  - Si-rô: đỏ, 8.424.000.
  - Cốc: vàng, 24.192.000, +21,7%.
  - Nước: vàng, 4.200.000, ×6,2.
  - VPP XML: xanh, chờ duyệt, 2.203.200.
  - VPP PDF: vàng, 850.500.
  - Đá viên: vàng, 1.600.000.
  - Hàng chờ 7, thông báo 1.
- **F3 Duyệt Cốc có OTP:** OTP sai thì báo lỗi. Duyệt xong thì xếp lịch. Bấm "Trả ngay": Đang chi khoảng 2,5 s, rồi Đã chi.
- **F4 Từ chối kèm thư:** tổng 19.872.000. Lý do OTHER thì không có thư.
- **F5 F12 Sữa:**
  - Khi đỏ không có nút Duyệt.
  - Gọi lại, xác thực, điều tra lại thì thành vàng, rồi duyệt 33.480.000 vào ACB 2468135791.
  - Nhánh "không hề yêu cầu": từ chối, không thư.
  - Nhánh "không liên lạc được": vẫn đỏ.
- **F6 F7 Si-rô:** đặt cọc 8.424.000, quán xác nhận nhận hàng, duyệt giải ngân, PO sang "Đã nhận đủ".
- **F7 Duyệt hàng loạt:**
  - Lô 3 khoản, 4.653.700. Cốc và nước bị loại. Hàng chờ 7→4.
  - Hủy lịch thì về chờ duyệt.
- **F8 Upload XML:** 5 bot lần lượt, xanh, tự chi. File lỗi báo "thiếu thẻ DLHDon".
- **F9 Chat:** toàn bộ là mock.
- **F10 Báo cáo, CSV, chi ngoài hóa đơn.**
- **F11 Mandate:** chặn trần 30 tr ở client, OTP thì lên v4.
- **F12 Cài đặt:** lưu localStorage.
- **F13 DemoDock:** cảnh báo chéo, sang ngày, khôi phục.

## Hiệu ứng phụ thuộc dữ liệu (dễ vỡ khi sang HTTP/SSE)

- **E1:** `signIn` chờ prefetch (`App.tsx:23-30`).
- **E3:** pane trượt, `RightPane.tsx:65-70`. Cần skeleton khi async.
- **E4:** panel rail hover, nên prefetch.
- **E7, E20:** điều tra sống `Decision.tsx:79-107`. Tick 250 ms theo `at_ms`, mỗi bước 1,1 s.
- **E9:** biên nhận lúc `paid`.
- **E15–E17:** `ThinkingTimeline` (spotlight 1,1 s, poll 250 ms).
- **E18, E19:** đổi thread, poll 500 ms tin `pending`.
- **E42:** đổi màu/trạng thái đồng bộ ở mọi nơi. Thật cần `/m/events` kèm invalidate.
- **E43:** "Đang chi" thành "Đã chi".
- **E44, E45:** form duyệt và step-up.

Landing (E25–E41) là hiệu ứng tĩnh, không phụ thuộc backend.

## Chỗ UI tự tính nghiệp vụ, phải chuyển về backend

- **L1:** nút rẽ theo `status` và `unlockOf`. Thay bằng `allowed_actions`.
- **L2:** UI tự hash `action_hash`/`intent_hash` (`sandbox/hash.ts`).
- **L3:** OTP phát ở client.
- **L4:** xem trước thư trước khi `:reject`.
- **L5:** lý do từ chối mặc định.
- **L6:** gom nhóm hàng chờ ở client.
- **L7:** điều kiện nút Duyệt.
- **L8:** `pay_on`.
- **L9:** dòng tiền.
- **L10:** báo cáo.
- **L11:** trần mandate.
- **L12:** biên nhận và số dư sau.
- **L13:** truy vết.
- **L14:** `open_account_change` tự tìm hóa đơn.
- **L15:** câu trả lời chat dựng ở UI.
- **L16:** parse XML, kiểm tổng, chống trùng ở client.
- **L17:** đồng hồ giả.
- **L18:** giữ màu cũ khi điều tra lại.

## Lỗi quan sát được (sandbox)

- **B1:** điều tra lại vẫn hiện pill Đỏ cũ cùng nhãn "Đang điều tra".
- **B2:** Si-rô sau giải ngân vẫn Đỏ, kết luận "Chưa có phiếu nhập" vẫn còn.
- **B3 (trung bình):** từ chối hóa đơn lừa đảo mặc định soạn thư gửi người bán, trái D-FRAUD-REJECT.
- **B4 (trung bình):** tải lại đúng file cũ (cùng sha256) bị báo `DUPLICATE_INVOICE`. Docs nói phải là no-op.
- **B5:** hover rail đôi khi không mở panel.
- **B6:** chat seed ghi cứng số liệu.
- **B7:** kế toán và quản lý quán thấy nút duyệt của chủ chuỗi.
- **B8:** đồng hồ giả.
- **B9:** intro chỉ phát một lần mỗi tab.
- **B10:** video cần ffmpeg.
