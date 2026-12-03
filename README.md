# PayMatch

Đội kế toán AI kiểm hóa đơn nhà cung cấp trước khi trả tiền, cho chuỗi cửa hàng trên MoMo Doanh Nghiệp.

- App: https://paymatch.loanhviet.dev
- Console MoMo: https://console.paymatch.loanhviet.dev

## Cấu trúc thư mục

```
apps/
  web/              App cho chủ chuỗi, kế toán, quản lý quán (React + Vite)
  console/          Console cho nhân viên MoMo (React + Vite)
services/
  core/             API nghiệp vụ (merchant, console, internal) và core-worker
  agent-runtime/    Đội agent AI (LangGraph), chỉ gọi internal-api
  payment-gate/     Cổng thanh toán, nơi duy nhất chuyển tiền
  sim-world/        Mô phỏng MoMo, ngân hàng, hộp thư, dữ liệu demo
packages/           Thư viện dùng chung (contracts-py được sinh tự động)
contracts/          OpenAPI, JSON Schema, sự kiện: nguồn chuẩn của API
plugins/bots/       Manifest các bot
infra/              docker-compose và SQL khởi tạo Postgres
eval/               Bộ đánh giá agent
tests/              Test kiến trúc, contract, e2e
docs/               Tài liệu thiết kế
```

## Yêu cầu

Docker + Docker Compose, Python 3.11+ với [uv](https://docs.astral.sh/uv/), Node.js 20+.

## Chạy trên máy

```bash
make install                                   # cài Python workspace
npm --prefix apps/web install
npm --prefix apps/console install

cp .env.example .env                           # chỉnh LLM nếu cần, xem bên dưới
make up                                        # Postgres, migration + seed demo, toàn bộ service

npm --prefix apps/web run dev                  # http://localhost:5173
npm --prefix apps/console run dev              # http://localhost:5174
```

Cổng: merchant-api 8001, console-api 8002, internal-api 8003, gate 8100, sim-world 8200, Postgres 5432.

Dừng: `make down`. Xóa sạch dữ liệu: `docker compose -f infra/docker-compose.yml down -v`.

### LLM

Đặt trong `.env`:

| Biến | Ý nghĩa |
|---|---|
| `LLM_MODE` | `replay` (mặc định, chạy lại cassette), `live` (gọi LLM thật), `record` (gọi thật và ghi cassette) |
| `LLM_BASE_URL`, `LLM_API_KEY` | Endpoint tương thích OpenAI, dùng cho `live` và `record` |
| `AGENT_WORKER_SLOTS` | Số job agent chạy song song (mặc định 10) |

## Kiểm thử

```bash
make test        # Python + web + console
make test-db     # test DB (testcontainers)
make test-e2e    # e2e trình duyệt, cần stack đang chạy
make eval        # đánh giá agent
make contracts   # sinh lại model từ contracts/
```

## Tài liệu

- [docs/README.md](docs/README.md): mục lục
- [AGENTS.md](AGENTS.md): quy tắc khi đóng góp code
