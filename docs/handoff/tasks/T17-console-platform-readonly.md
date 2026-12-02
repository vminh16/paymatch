# T17 — Console nền tảng, chỉ đọc (tenant, cửa hàng, tool, bot, model, trần)

Skills: `tdd` (test trước cho từng endpoint), `codebase-design`. Không dùng `implement` (nó commit). Không commit, không push.
Đọc trước: `AGENTS.md`, `docs/05-api/console-api.md` (§1 vai, §6 "Nền tảng"), `docs/02-architecture/architecture.md`, `docs/handoff/tasks/UI-checklist.md` (mục Change guards áp dụng nguyên văn).

## Mục tiêu
Nhân viên nền tảng (vai `platform_admin`, PA; một số màn cho cả `risk_lead`, RL) xem được trên Console: khách hàng (tenant) và cửa hàng của họ, danh mục tool và tenant nào được cấp, bot và chỉ số chất lượng, cấu hình model, trần nền tảng. **Chỉ đọc**: không làm cấp/thu quyền tool, không PATCH model-configs, không rollback bot (để sau demo).

## Việc làm, theo thứ tự (contract trước)
1. **Docs + contract.** Trong `docs/05-api/console-api.md` §6: bỏ nhãn *(lộ trình)* cho các dòng GET làm trong task này, thêm `GET /console/tenants/{tenant_id}/stores` (PA RL) → `[{store_id, name, address, status}]` (lấy đúng cột có trong `core.stores`; không có cột thì không bịa). Ghi rõ Console vẫn **không** đọc hóa đơn tenant. Thêm vào `contracts/openapi/core-console.yaml` các GET:
   `/console/tenants`, `/console/tenants/{tenant_id}/stores`, `/console/tools`, `/console/tool-grants` (lọc `tenant_id`, `tool_id`), `/console/bots`, `/console/bots/{bot_id}/metrics`, `/console/model-configs`, `/console/policies`. Tên trường lấy đúng theo docs và bảng DB. Chạy `make contracts`; không sửa tay `packages/contracts-py`.
2. **API** trong `services/core/src/core/entrypoints/console_api.py` (đọc từ `core.tenants`, `core.stores`, `control.tools`, `control.tool_grants`, `control.bot_definitions`, `control.bot_versions`, `control.model_configs`, `PlatformLimits`). Theo đúng cách các endpoint console hiện có làm: xác thực staff JWT, kiểm vai, ghi access log nếu các endpoint đọc khác ghi, phân trang như `/console/alerts`. Sai vai → lỗi giống các endpoint hiện có (403). `metrics`: tính từ dữ liệu job/finding có sẵn; trường không tính được thì trả `null`, không bịa số. Không lộ khóa API, `LLM_API_KEY*`, hay dữ liệu hóa đơn.
3. **Console UI** (`apps/console`): thêm trang "Nền tảng" trong Shell, chỉ hiện với vai được phép (theo cách `allowedPage` đang làm). Các mục: Khách hàng (bấm một tenant → danh sách cửa hàng), Tool (mỗi tool: tên, mô tả, số tenant được cấp; bấm → danh sách cấp quyền), Bot (tên, phiên bản active, chỉ số), Model, Trần nền tảng. Có trạng thái đang tải, lỗi kèm "Thử lại", danh sách rỗng. Chữ hiển thị tiếng Việt, không hiện mã/enum/id thô trên giao diện (luật "No codes on UI"; id chỉ dùng nội bộ). Dùng các thành phần sẵn có trong `apps/console/src/lib` (`Card`, `Pill`, `Button`, `useConsoleData`…).
4. **Docs quyết định:** thêm một dòng vào bảng quyết định `architecture.md` §9: Console nền tảng chỉ đọc cho demo; thao tác ghi để sau.

## Gate bắt buộc (chạy và dán output)
- `make contracts` (không còn diff sau khi chạy lại)
- `uv run --all-packages pytest -q services/core/tests -k console` và test mới; test DB đánh `@pytest.mark.db` (sandbox của bạn không có Docker: ghi rõ test DB chưa chạy được, người điều phối sẽ chạy)
- `cd apps/console && npx tsc -b --noEmit && npx vitest run && npm run lint`
- `git diff --check`

## Test phải có
- Mỗi endpoint: đúng vai thì 200 với dữ liệu seed; sai vai 403; không có token 401. `stores` của tenant không tồn tại → 404 theo cách hiện có.
- Không có trường bí mật nào trong response (test kiểm tên trường).
- UI: trang Nền tảng ẩn với nhân viên không có vai PA/RL; hiện danh sách tenant → bấm ra cửa hàng; lỗi tải có "Thử lại".

## Tự kiểm và báo cáo (bắt buộc, theo từng mục)
1. Output từng gate ở trên.
2. Danh sách file đã sửa; danh sách "đụng nhưng không định đổi" và cách đã kiểm.
3. Mọi assertion bị xóa/nới (nếu có) kèm lý do.
4. Chỗ nào docs và DB không khớp (cột thiếu, tên khác): ghi ra, không tự bịa.
