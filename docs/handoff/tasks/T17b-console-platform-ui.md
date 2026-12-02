# T17b — Sửa và làm gọn giao diện Console "Nền tảng"

Skills: `tdd`, `codebase-design`. Không dùng `implement`. Không commit, không push.
Đọc trước: `AGENTS.md`, `docs/05-api/console-api.md` §6, `docs/handoff/tasks/UI-checklist.md` (Change guards áp dụng nguyên văn), `apps/console/src/pages/Platform.tsx` và các trang Console khác để theo cùng kiểu (Risk.tsx dùng bố cục danh sách + chi tiết).

## Quyền của bạn trong task này
Bạn được chạy test, Playwright/Chrome và Docker. Stack đang chạy (`docker compose --env-file .env -f infra/docker-compose.yml`), web ở http://127.0.0.1:5173, Console ở http://127.0.0.1:5174 (Vite dev, tự nạp lại), console-api ở 8002.
**Cấm:** `make up`, `make down`, `make reset`, `docker compose down`, `down -v`, chạy service `core-migrate` (nó nạp lại dữ liệu core mà không đặt lại Gate → lệch dữ liệu), xóa volume, sửa `.env`. Nếu cần build lại một service: `docker compose --env-file .env -f infra/docker-compose.yml build <svc> && docker compose ... up -d --no-deps <svc>` với `LLM_MODE=live` trong môi trường. Nếu cần chạy migration mới: `docker compose ... run --rm --no-deps core-migrate python -m core.persistence.migrator` (chỉ migrator).
Một agent khác đang dò giao diện web cùng lúc: không đặt lại dữ liệu demo, không duyệt/chi tiền.

## Lỗi phải sửa (đã thấy trên màn thật)
1. Bấm một công cụ hoặc một trợ lý thì phần chi tiết (khách hàng được cấp quyền / chất lượng trợ lý) hiện ở cuối trang, dưới danh sách dài → người dùng không thấy gì đổi. Làm như mục Khách hàng: chi tiết hiện cạnh danh sách (cột phải trên màn rộng, ngay dưới mục được chọn trên màn hẹp), mục đang chọn được đánh dấu rõ, có nút đóng.
2. Tên công cụ/trợ lý là nút nhưng trông như nhãn. Cả thẻ phải bấm được (hover, focus rõ, `aria-pressed`/`aria-expanded`), dùng thành phần sẵn có.
3. Thẻ trợ lý hiện "Chưa có dữ liệu đối chiếu mẫu trợ lý khách hàng" vì `tenant_bot_count` là null → ẩn dòng này khi không có dữ liệu.
4. Công cụ `daily_digest` hiện nhãn chung chung "Công cụ kiểm tra". Mọi công cụ phải có nhãn tiếng Việt riêng, đúng nghĩa (lấy cách đặt nhãn đang có trong repo; thêm nhãn còn thiếu). Viết test: mọi `tool_id` trong seed `control.tools` đều có nhãn riêng, không rơi về nhãn mặc định.
5. Danh sách trợ lý thiếu Kế toán trưởng. Tìm nguyên nhân (scope, bản ghi, lọc trong hàm SQL…). Nếu Kế toán trưởng là bot hệ thống theo docs (`docs/03-agents/agent-roster.md`) thì phải hiện; nếu docs nói khác thì ghi rõ lý do trong báo cáo, không đoán.

## Làm gọn thêm (giữ nhỏ, cùng kiểu Console hiện có)
- Mỗi mục có một câu mô tả ngắn cho người vận hành biết mục đó để làm gì.
- Số liệu chất lượng trợ lý trình bày dễ đọc (ví dụ thanh tỉ lệ an toàn/cần xác minh/bị chặn), chỉ số không có dữ liệu thì ghi "chưa đủ dữ liệu" thay vì để trống.
- Kiểm ở 900 px, 1280 px, 1920 px: không tràn ngang, không chữ dính mép.
- Không hiện mã/enum/id thô (luật "No codes on UI").

## Gate bắt buộc (chạy và dán output)
- `cd apps/console && npx tsc -b --noEmit && npx vitest run && npm run lint`
- `uv run --all-packages pytest -q services/core/tests -k console` (có Docker: chạy cả test `@pytest.mark.db`)
- `make contracts` không sinh diff (nếu bạn đổi contract)
- `git diff --check`
- Tự mở Console bằng Playwright, đăng nhập "Trần Minh Quân", chụp trước/sau cho từng lỗi 1–5 ở 1280 px và 900 px, lưu ảnh vào `/tmp/claude-1000/-home-minh-Desktop-paymatch/18dd46a4-7b5c-41ad-bebe-1d9793f57651/scratchpad/t17b-shots/` (đặt tên `before-<n>.png`, `after-<n>.png`). Không thêm file Playwright tạm vào repo (để ngoài repo hoặc xóa trước khi báo cáo).

## Báo cáo (bắt buộc)
1. Output từng gate. 2. File đã sửa; "đụng nhưng không định đổi" và cách kiểm. 3. Assertion bị xóa/nới (nếu có). 4. Nguyên nhân lỗi 5. 5. Đường dẫn ảnh trước/sau.
