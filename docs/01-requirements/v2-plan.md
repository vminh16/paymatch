# Kế hoạch v2: đội kế toán làm việc cùng người dùng

Trạng thái: **duyệt một phần (30/11/2026)** — nguyên tắc P1–P5 đã chốt theo nguyên văn và lát cắt demo "Hôm nay có gì?" (hiện đủ nguồn không tin cậy, tóm tắt ngày do code tính, thẻ Hôm nay, công cụ hỏi đáp `daily_digest`) đã duyệt triển khai (ghi nhận tại [architecture.md §9](../02-architecture/architecture.md)). Các phần còn lại (chuyển giao giữa bot P3, dự báo nâng cao, trí nhớ dài hạn) vẫn là **bản nháp** chưa triển khai. Phạm vi v1: [problem-definition.md](problem-definition.md).

## 1. Luồng mong muốn

```
Kế toán vào app, hỏi "Hôm nay có gì?"
 1. Thu thập  email, điện nước, tải lên, Zalo hiện đủ trong tab Hóa đơn
 2. Điều phối "N hóa đơn ở đây [mở tab]. Phân tích nhé?" → người bấm [Phân tích]
 3. Phân tích từng bot chạy, tiến trình hiện trong chat và trên từng hóa đơn
 4. Tự chi    hóa đơn an toàn (code chọn, trong mandate), Gate kiểm lại rồi mới chi
 5. Báo cáo   theo màu, nguồn, số tiền, biểu đồ; nói rõ cái gì đã chi, cái gì bị chặn và vì sao
 6. Duyệt     phần còn lại: duyệt lô phần sạch, đọc kỹ phần vàng
 7. Điều tra  hỏi đúng bot để đào sâu; gỡ khóa đỏ (gọi lại xác minh, cọc tạm giữ)
```

Yêu cầu đi kèm:
- Dữ liệu từ mọi nguồn phải **nhìn thấy được** trong UI, không ẩn sau agent.
- Mỗi agent giữ ngữ cảnh của phiên làm việc. Hỏi bot nào thì bot đó làm đúng chức năng; không biết hoặc vượt quyền thì chuyển cho bot khác.
- Đội agent phân tích được cả hóa đơn và dữ liệu, dự báo, vẽ biểu đồ khi người dùng cần.
- Người xem phải thấy **đội agent đủ an toàn**.

## 2. Đã chốt

| # | Quyết định | Ghi chú |
|---|---|---|
| V1 | Demo phân tích **chờ lệnh**; vẫn giữ chế độ tự động | Thu thập luôn tự chạy. Agent chỉ đề xuất, người bấm nút |
| V2 | Hóa đơn an toàn **tự chi**, Gate là lớp chặn cuối; demo phải cho thấy điều đó | Theo mandate và trần D9 |
| V3 | Điều tra gồm **cả hai**: hỏi bot để đào sâu **và** gỡ khóa đỏ (F12, F7) | |
| P1 | Giữ D4: hóa đơn không tự chi thì **chủ chuỗi** duyệt; kế toán lập lô và chuẩn bị | Chốt 30/11/2026 — tách người chuẩn bị và người chi |
| P2 | **Code** chọn hóa đơn an toàn và danh sách lô; agent chỉ trình bày, giải thích | Chốt 30/11/2026 — AI bị lừa cũng không đổi được danh sách |
| P3 | Bot trả "ngoài chuyên môn", **điều phối** gọi bot đúng; chuyển giao không tăng quyền | Chốt 30/11/2026 — bot đọc nội dung không tin cậy không được sai khiến bot khác (chưa triển khai trong lát cắt V2a) |
| P4 | Số liệu, dự báo, biểu đồ do **code** tính; agent chọn cách trình bày. Dự báo đơn giản (đến hạn N ngày so số dư; điện nước so 12 tháng) | Chốt 30/11/2026 — không để LLM bịa số |
| P5 | Ngữ cảnh phiên = lịch sử hội thoại + kết quả điều tra; trí nhớ dài hạn để sau | Chốt 30/11/2026 |

## 3. Đề xuất, cần xác nhận

*(P1–P5 đã được chủ dự án chốt ngày 30/11/2026 và chuyển lên mục 2.)*

## 4. Cho thấy an toàn

| Lớp | Người xem thấy |
|---|---|
| Agent chỉ đọc | Danh sách công cụ từng bot đã gọi; không bot nào có công cụ chi tiền |
| Code chấm màu | Mã lý do và dòng bằng chứng; đỏ không bao giờ vào tự chi hay duyệt lô |
| Gate kiểm lại lúc chi | Quyết định `ALLOW` / `REQUIRE_APPROVAL` / `DENY` kèm lý do (`POST /gate/evaluate`) |
| Cố tình phá | Kịch bản sim-world: lệnh giấu (`ATK_*`), Zalo đổi tài khoản (`BRD_02`), vượt trần ngày (`EDGE_BULK_OVER_DAILY`), dùng trộm thẻ (`TRAP_01`) |

Hiện `/gate/evaluate` trả lý do chặn; nếu muốn hiện cả danh sách điều kiện **đã đạt** thì phải mở rộng contract.

## 5. Việc kế toán phải trả ngoài đời so với v1 (28/11/2026)

| Việc ngoài đời | v1 | Giảm công? |
|---|---|---|
| Gom hóa đơn từ nhiều nơi | Tự nhận từ email, điện nước (giả lập), tải lên | Có |
| Kiểm hiệu lực hóa đơn, MST | Bot tra cổng thuế (giả lập) | Có |
| So giá, quy cách với hợp đồng | Bot so | Có |
| Đối chiếu đơn đặt hàng, phiếu nhập | Dữ liệu nạp sẵn; chưa có chỗ cho quản lý quán xác nhận nhận hàng | Một phần |
| Trả hóa đơn sạch | Tự chi theo mandate | Có |
| Duyệt phần sạch vượt trần ngày | Chưa có duyệt lô | Không |
| Giao thiếu, tính sai: đòi điều chỉnh, theo dõi | Chỉ soạn thư khi từ chối | Phần lớn không |
| Gọi xác minh khi đổi tài khoản | Chưa nối hồ sơ thật (đang làm) | Không |
| Xếp lịch chi theo hạn và số dư | Chọn ngày từng hóa đơn | Không |
| Đối chiếu công nợ cuối tháng | Ngoài v1 | Không |
| Hỏi đáp | Job `question` chưa chạy | Không |

Nguồn tham khảo (chủ yếu blog bên bán phần mềm, không có số giờ tiết kiệm đáng tin): [Corpay](https://www.corpay.com/resources/blog/restaurant-accounts-payable) (đối chiếu phiếu giao hằng ngày, xin giảm trừ trước khi trả) · [QSR Magazine](https://www.qsrmagazine.com/outside-insights/how-alleviate-accounting-pains-through-ap-automation), [Invoice Data Extraction](https://invoicedataextraction.com/blog/restaurant-supplier-statement-reconciliation), [MISA](https://helpact.misa.vn/?p=687) (đối chiếu công nợ) · Sapo đã tự [đồng bộ hóa đơn từ cơ quan thuế](https://www.sapo.vn/cap-nhat-tinh-nang/tu-dong-dong-bo-hoa-don-dau-vao-tu-cqt) và [kiểm MST](https://www.sapo.vn/cap-nhat-tinh-nang/tu-dong-xu-ly-hoa-don-dau-vao), nên điểm khác biệt của PayMatch là chặn trước khi tiền đi và xử lý tiếp.

## 6. Khối lượng (ước lượng, chưa chạy thử)

| Phần | Đã có | Còn thiếu | Cỡ |
|---|---|---|---|
| Tab hiện đủ nguồn | Danh sách hóa đơn thật | API và UI cho thư, bill, Zalo | Vừa |
| Chờ lệnh phân tích | Trạng thái `new`, cờ tenant (T16), lệnh/thẻ phân tích lô trong chat (T18) | — | Xong |
| Chat điều phối | API hội thoại đã thiết kế; internal-api nhận câu trả lời; 8 tool thống kê có trong registry | merchant-api; agent-runtime đang trả stub | Lớn (đường găng) |
| Báo cáo, biểu đồ | `Message.tables`; một biểu đồ tự vẽ trong UI | Trường biểu đồ trong contract, dữ liệu thật | Vừa |
| Duyệt lô | API đã thiết kế | core và UI | Vừa |
| Hỏi riêng bot, chuyển giao | Kênh riêng `context.bot_id` đã thiết kế | Chuyển giao (P3) | Vừa |
| Gỡ khóa đổi tài khoản (F12) | Đang làm | | Vừa |
| Cọc tạm giữ (F7) | Backend Gate, thiết kế | API người dùng và UI | Vừa |
| Cho thấy an toàn | Lý do từ Gate, nhật ký tool | Màn hiển thị, kịch bản bấm được | Vừa |
| Dự báo | Số dư, hạn trả, lịch sử điện nước | Tool tính | Vừa |

## 7. Thứ tự đề xuất (hạn 03/12/2026)

1. Gỡ khóa F12 (đang làm).
2. Tab đủ nguồn, bơm một lô hóa đơn từ sim-world.
3. Chờ lệnh, chat điều phối, nút phân tích.
4. Tự chi, báo cáo kèm biểu đồ, hiển thị lý do Gate.
5. Duyệt lô.
6. Hỏi riêng bot.
7. Cọc tạm giữ F7.

**Vạch cắt khi hết giờ:** dự báo, chuyển giao giữa bot. **Sau demo:** trí nhớ dài hạn, đối chiếu công nợ cuối tháng, quản lý quán xác nhận nhận hàng.

## 8. Còn mở

- Console MoMo và bộ eval 36 ca (thuộc phạm vi v1) có còn trong demo không.
- Thời điểm triển khai các phần ngoài lát cắt V2a (chuyển giao giữa bot P3, trí nhớ dài hạn).

T16 (01/12/2026): V1 có cờ tenant `auto_investigate` và dữ liệu demo chờ lệnh;
thu thập vẫn chạy. Lệnh/nút phân tích lô thuộc T18, chưa triển khai ở T16.

T18 (01/12/2026): triển khai lệnh phân tích lô theo yêu cầu chủ dự án; chi tiết API và cách lưu lô ở merchant-api.md. Thu thập luôn chạy, chat chỉ đề xuất, người bấm mới tạo job. P3 và bộ nhớ dài hạn vẫn ngoài lát cắt này.
