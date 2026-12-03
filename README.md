# PayMatch — Khớp rồi mới chi

Đội kế toán AI kiểm từng hóa đơn nhà cung cấp **trước khi trả tiền**, cho chuỗi cửa hàng nhỏ trên MoMo Doanh Nghiệp.

Bảy trợ lý AI chia việc theo nghề: Kế toán trưởng điều phối, cùng Mua hàng, Công nợ, Chống gian lận, Thuế, Vận hành cửa hàng và Ngân quỹ. Các trợ lý đọc hóa đơn, so với hợp đồng, phiếu nhập và tài khoản nhận tiền, rồi báo lại. **Code** chấm màu cho từng hóa đơn:

- 🟢 **Xanh:** tự trả trong quy tắc chủ chuỗi đã ký.
- 🟡 **Vàng:** chờ chủ chuỗi quyết.
- 🔴 **Đỏ:** bị chặn.

AI không có quyền chi tiền. Chỉ cổng thanh toán **Payment Gate** được chuyển tiền, và nó kiểm lại quy tắc, hạn mức, tài khoản nhận ngay lúc chi.

## Dùng thử online

| | Link | Đăng nhập |
|---|---|---|
| App chủ chuỗi | https://paymatch.loanhviet.dev | Chọn **Nguyễn Thị Lan** ở "Tài khoản dùng thử", hoặc `0901000001` / `demo1234`. Tài khoản thứ hai: `0901000020` / `demo1234` |
| Console MoMo (đội rủi ro) | https://console.paymatch.loanhviet.dev | Qua lớp bảo vệ của trình duyệt, rồi bấm **Đăng nhập là Trần Minh Quân** |

Dữ liệu mô phỏng, không có tiền thật. Mã OTP hiện sẵn trên màn hình.

### Thử trong 5 phút

1. **Giao việc cho đội AI:** gõ "Hôm nay có gì?", rồi bấm **Phân tích … hóa đơn mới**.
2. **Xem kết quả:** đội AI kiểm xong trong khoảng 1 phút. Bấm từng hóa đơn để xem lý do, dòng sai trên hóa đơn gốc và kết luận của từng trợ lý.
3. **Duyệt cả lô:** **Hàng chờ duyệt** → **Xem trước duyệt hàng loạt**, rồi duyệt bằng một lần OTP.
4. **Xem tiền được trả:** bấm **Bảng điều khiển demo** (nút tròn góc dưới phải) → **Sang ngày tiếp theo**. Hóa đơn xanh chuyển sang **Đã chi**, kèm biên nhận.
5. **Hỏi chat:** "Hôm nay đã tự trả những khoản nào?". Mọi con số đều bấm được để mở đúng hóa đơn.

## Kiến trúc

| Thành phần | Cổng | Vai trò |
|---|---|---|
| `apps/web` | 5173 | App chủ chuỗi, kế toán, quản lý quán (React + Vite) |
| `apps/console` | 5174 | Console MoMo: cảnh báo, cảnh báo chéo, tra bằng chứng, ngắt khẩn cấp |
| `services/core`: merchant-api, console-api, internal-api | 8001, 8002, 8003 | Nghiệp vụ hóa đơn, chấm màu, duyệt, API cho agent |
| `services/core`: core-worker | | Nhận hóa đơn, xử lý sự kiện, chạy lịch chi |
| `services/agent-runtime`: agent-worker | | Đội trợ lý AI (LangGraph ReAct); không có quyền vào DB, chỉ gọi internal-api |
| `services/payment-gate`: gate | 8100 | Nơi duy nhất chuyển tiền |
| `services/sim-world` | 8200 | Mô phỏng MoMo, ngân hàng, hộp thư, cổng hóa đơn điện tử, dữ liệu demo |
| Postgres | 5432 | Mỗi service có user DB riêng |

Mỗi service theo kiến trúc hexagonal: `domain/` thuần Python, I/O nằm ở `adapters/`. API được định nghĩa trước trong `contracts/` (OpenAPI/JSON Schema).

## Chạy trên máy

```bash
make install            # uv sync toàn workspace
npm --prefix apps/web install && npm --prefix apps/console install
cp .env.example .env    # khóa dev mặc định đã có sẵn trong compose
make up                 # postgres → core-migrate (migration + seed demo) → các service
cd apps/web && npm run dev       # http://localhost:5173
cd apps/console && npm run dev   # http://localhost:5174
```

**Chế độ LLM:** agent-worker đọc biến `LLM_MODE`.

| Giá trị | Hành vi | Cấu hình cần thêm |
|---|---|---|
| `replay` (mặc định) | Chạy lại cassette đã ghi | Không cần |
| `live` | Gọi LLM thật | `LLM_BASE_URL`, `LLM_API_KEY` (hoặc `LLM_API_KEY_<BOT>` cho từng trợ lý) |
| `record` | Gọi LLM thật và ghi lại thành cassette cho test | Như `live` |

Số job chạy song song: `AGENT_WORKER_SLOTS` (mặc định 10) và `MAX_CONCURRENT_JOBS_PER_TENANT` (mặc định 12).

> Postgres local: `infra/init-gate-role.sql` chỉ chạy khi tạo volume mới. Mỗi lần `make up`, core nạp lại seed demo. Muốn xóa sạch cả sổ cái của Gate thì dùng `docker compose down -v`.

## Kiểm thử

```bash
make test        # lint + unit + bất biến an toàn + contract + agent (fake LLM/replay) + web + console
make test-db     # test DB (testcontainers Postgres 16)
make eval        # eval các ca BRD (mặc định replay)
make test-e2e    # e2e trình duyệt (Playwright + Chrome), cần stack đang chạy
```

## Tài liệu

- Bài toán và phạm vi: [docs/01-requirements/problem-definition.md](docs/01-requirements/problem-definition.md), BRD: [docs/01-requirements/PayMatch_BRD_v1.0.md](docs/01-requirements/PayMatch_BRD_v1.0.md)
- Kiến trúc và các quyết định đã chốt: [docs/02-architecture/architecture.md](docs/02-architecture/architecture.md)
- Đội agent, rào chắn, mã lý do, tool: [docs/03-agents/](docs/03-agents/)
- API: [docs/05-api/README.md](docs/05-api/README.md) · Mục lục đầy đủ: [docs/README.md](docs/README.md)
- Quy tắc khi code (cho người và AI agent): [AGENTS.md](AGENTS.md)
