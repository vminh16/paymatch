# Bàn giao: nối web vào backend thật (viết 30/11/2026)

Hạn: **03/12/2026**, demo chạy đúng quan trọng hơn nhiều tính năng. Nhánh: `feat/web-merchant-ui`. Đọc [AGENTS.md](../../AGENTS.md) trước.

## 1. Việc đang làm

Yêu cầu gốc của chủ dự án (28/11):

> "sửa toàn diện hết để UI khớp với backend theo đúng lộ trình đã vạch ra, chưa tối ưu prompt hay v2 gì cả, tập trung hoàn thiện nốt cho tôi phần nối, đảm bảo agent chạy thật, không mock, xóa hết data mock, gội lại thành 1 hoặc 2 account sau khi nối xong."

Chỉ làm v1. v2 ([ghi nhận riêng](#7-việc-còn-mở)) chưa bắt đầu.

## 2. Trạng thái

| Bước | Nội dung | Trạng thái |
|---|---|---|
| 0–9 | Baseline, đăng nhập, hóa đơn + SSE, hàng chờ, tải lên, duyệt/OTP, chi/hủy/điều tra lại, đổi tài khoản, cọc tạm giữ, quy tắc chi + duyệt hàng loạt | Đã commit |
| 10a–10d | Hội thoại, job hỏi đáp chạy model thật, giao diện chat, công cụ thống kê trung thực | Đã commit (đến `32f63d1`) |
| **11a** | Các màn tiền: ví, chi ngoài hóa đơn, tóm tắt ngày, thống kê, lịch sử, dòng tiền | Đã commit 30/11 (sau 3 vòng Sonnet) |
| 11b | Xem chứng từ gốc + nhập tay cho PDF/ảnh | Đã commit 30/11 (3 vòng Sonnet, 9 lượt Codex: lỗi chủ yếu chỉ lộ với DB thật và test kịch bản agent) |
| 11c | Truy vết hóa đơn, mua hàng, bỏ nốt dữ liệu giả ở màn thật | Đề sẵn: [T11c1 truy vết](tasks/T11c1-trace.md), [T11c2 mua hàng](tasks/T11c2-purchasing.md) |
| 12 | Bảng demo → sim-world, xóa sandbox, reset | Chưa viết đề (mục 4) |
| Console | Console MoMo bản tối thiểu | Chưa viết đề (mục 4) |
| Kiểm cuối | Backlog + so toàn bộ baseline | Chưa làm |

### Kết quả kiểm 11a

- Vòng 1: 5 lỗi chặn (tự chi đếm 0đ, ngày lấy theo máy, khoản bị chặn ngoài 7 ngày bị báo 0đ, mất nhãn trường người bán, năm "1202" làm sập tab) cùng vài chỗ lộ mã. Đã sửa (T11a5, T11a6).
- Vòng 2, thêm so baseline và so trước/sau: mất các phần tử có nguồn thật (thanh hạn mức, ô chi ngoài hóa đơn, biểu đồ cột, số dư ví, cột CSV, số tháng ở thanh bên, panel dòng tiền gọn), hồi quy giờ "08:00"/"Hôm qua", e2e bị nới. Đã sửa (T11a7).
- Vòng 3: đạt. Số liệu khớp API và SQL (đã chi tháng 11: 171.606.382đ = 64.214.483đ qua Gate + 107.391.899đ công nợ trước PayMatch).
- Cổng lúc commit: 990 test Python (gồm Postgres), 432 web, 26 console, lint 11 cảnh báo cũ, e2e 33 đạt / 18 bỏ qua, e2e không ghi dữ liệu thật.

## 3. Luật của chủ dự án

### Vòng lặp bắt buộc cho MỌI lỗi hoặc thay đổi

> 1. gpt-6.1-sol viết code theo đề có skill, task, kỳ vọng, gate và tự đối chiếu.
> 2. Tôi chạy lại gate, test Postgres, e2e và đọc diff.
> 3. Với task có đụng UI, Sonnet đối chiếu độc lập trên trình duyệt.
> 4. Đạt hết mới commit.

("Tôi" là người điều phối.) Không đạt thì quay lại bước 1; người điều phối không tự sửa, không bỏ bước 3.

- **Codex sửa code** (29/11: "Tạm dừng đi, giờ chỉ dùng codex sửa code th"). Không giao subagent khác, kể cả khi hết quota. Model `gpt-6.1-sol`, suy luận `medium` (sửa test nhỏ: `low`). Không dùng `gpt-6.1-terra`.
- **Việc nhỏ người điều phối tự sửa** (30/11: "Cái nào nhỏ thì bạn tự sửa luôn để tăng tốc độ triển khai"): sửa chỉ ở test, hoặc vài dòng trong một file với nguyên nhân rõ (nhãn, điều kiện, locator, import). Việc lớn hay xuyên tầng (route mới, contract, migration, UI nhiều file) vẫn giao Codex. Bản tự sửa vẫn qua đủ cổng, test Postgres, e2e và Sonnet (nếu đụng UI). Không sửa khi Codex đang chạy trên cùng cây làm việc.
- Người nhận không có Codex hoặc muốn làm cách khác: **hỏi chủ dự án trước**.
- **Hết quota tuần của Codex: báo chủ dự án ngay** để họ reset, đừng chỉ ngồi chờ. Xem mức dùng ở file rollout mới nhất trong `~/.codex/sessions`, trường `rate_limits` (`primary` = 5 giờ, `secondary` = tuần). Một đợt lớn tốn khoảng 7–10% quota tuần, mỗi lượt sửa thêm 2–5%.
- **Làm tuần tự**, không chạy song song nhiều luồng.

### Luật chặn commit (phương án A)

Một lỗi do agent kiểm tìm ra chỉ chặn commit nếu: hiện nội dung **sai hoặc gây hiểu nhầm**, đụng **tiền hoặc bảo mật**, làm người dùng **kẹt** (hoặc không xem/khôi phục được kết quả), hoặc là thứ **thay đổi này vừa làm hỏng**. Lỗi thẩm mỹ, góc hẹp vào backlog, sửa một lượt ở cuối. **Tối đa 2 vòng** Sonnet mỗi đợt; vòng 2 chỉ kiểm lại lỗi đã báo.

### Luật giao diện

- "Giao diện thật, backend thật", agent chạy model thật, không mock. Chấp nhận agent chậm; quan trọng là **đúng** và hiểu luồng.
- **Nghiêm cấm hiện tag, mã, id, enum** trên UI, kể cả trong câu trả lời của model, bảng, tooltip, file xuất, thông báo lỗi. Chặn bằng code, không chỉ bằng prompt.
- Không viết lại dữ liệu nghiệp vụ hay chữ người dùng gõ khi lọc mã.
- Mọi khẳng định có bằng chứng đọc được. Ưu tiên rõ ràng, minh bạch, tiện nhất cho người dùng.
- Checklist cho mỗi màn: [UI-checklist.md](tasks/UI-checklist.md) (dán vào mọi đề có UI).

### Hai mốc so sánh cho mọi lần kiểm (30/11: "sonnet kiểm nhưng phải có mốc để so")

| Mốc | Bắt lỗi gì |
|---|---|
| **Baseline** sandbox 28/11: [baseline-ui.md](baseline-ui.md), spec gốc `git show 78ecefb:apps/web/e2e/<spec>` | Luồng và hiệu ứng còn như thiết kế ban đầu không |
| **Trước / sau**: commit gần nhất dựng thành worktree (`git worktree add --detach <thư mục> HEAD`, symlink `node_modules`), chạy web ở cổng khác, cùng backend, cùng vai, khổ 1280 px, so với bản đang sửa | "Sửa chỗ này hỏng chỗ kia": màn không định đổi mà khác đi là **lỗi chặn** |

- Bảng so baseline, mỗi dòng một phần tử: bằng / khác có chủ đích (dẫn dòng quyết định) / mất / không kiểm được. Phần tử bị mất mà có nguồn dữ liệu thật thì tính là hỏng.
- **e2e đạt không chứng minh tương đương**: bộ spec đã viết lại nhiều và còn test `fixme`. Chỉ được nói "tương đương baseline" sau khi so đủ F1–F13 ở cuối bước 12. Đề 11a vòng 1 đã quên yêu cầu này.
- Bản "trước" chạy trên backend mới; thay đổi hành vi backend thì phải bắt bằng mốc baseline.

### Chống "sửa chỗ này hỏng chỗ kia" (30/11)

Bằng chứng trong các đợt trước: bộ lọc mã viết lại dữ liệu thật, màn có nguồn thật bị xóa, nút trên thanh bên mất, lỗi chỉ hiện với DB thật, test bị nới để đạt (phần 11a chưa commit bỏ 60 dòng kiểm, thêm 87).

- Đề cho Codex luôn kèm mục **Change guards** trong [UI-checklist.md](tasks/UI-checklist.md): không xóa, đổi tên, ẩn phần tử nếu đề không yêu cầu; sửa code dùng chung thì liệt kê nơi gọi và thêm test cho nơi không liên quan; không xóa hay nới dòng kiểm; liệt kê chỗ đã sửa ngoài đề.
- Người điều phối, trước khi giao Sonnet: đọc mọi phần bị xóa trong diff (JSX, nhãn, route) và đếm dòng kiểm bị bỏ, rồi đọc từng dòng:
  `git diff -U0 -- '*.test.ts' '*.test.tsx' 'apps/web/e2e/*' 'services/*/tests/*' 'tests/*' | grep -E "^-.*(expect\(|assert )"`
- Đề nhỏ: 11a đụng khoảng 60 file và tốn 6 lượt. Tách đề lớn (11c thành truy vết và mua hàng).
- Mức suy luận Codex giữ `medium` vì quota.

### Cấu trúc một đề cho Codex

Skill (`tdd`, `diagnosing-bugs`, `codebase-design` trong `~/.agents/skills`; **không** dùng `implement` vì nó tự commit) · điểm đặt test đã chốt · task · kết quả mong đợi · gate kèm bằng chứng · điều cấm (không thêm dependency, không docker/network, không đụng bản nháp, không sửa tay `contracts-py`, không commit, không dùng sub-agent) · tự đối chiếu · báo cáo ngắn. Codex không có Docker: dặn viết test DB cẩn thận (dựng dữ liệu bằng helper ingest sẵn có, `seeded_db` không có hóa đơn), người điều phối tự chạy.

```bash
systemd-run --user --scope -q -p MemoryMax=8G -p MemorySwapMax=0 \
  codex exec -m gpt-6.1-sol -c model_reasoning_effort=medium -s workspace-write -C "$PWD" \
  -o <report.md> "$(cat <task.md>)" < /dev/null > <log.txt> 2>&1
```

### Luật khác

- Spec là docs; contract trước (`contracts/` → `make contracts`); đổi quyết định thì thêm dòng vào bảng trong [architecture.md](../02-architecture/architecture.md). Code và docs lệch nhau thì dừng và hỏi.
- Hỏi trước khi thêm dependency. Hỏi trước khi reset hay nạp lại dữ liệu.
- Không in `LLM_API_KEY`, không đọc/in `.env`; không gửi thông tin cá nhân của chủ dự án ra dịch vụ ngoài. **Repo này công khai.**
- Không thêm dòng attribution vào commit/PR. Chỉ commit trên máy; push thì hỏi trước.
- Không commit bản nháp: `plugins/bots/*/role.md`, `services/agent-runtime/prompts/business_context.md`, `docs/03-agents/prompt-architecture-draft.md`, `docs/01-requirements/v2-plan.md` (chỉ có trên máy chủ dự án).
- Lệnh nặng giới hạn RAM 8 GB (máy 15 GB, không swap, đã từng crash); kiểm RAM trống, không để tiến trình rác; không tắt phiên/daemon khác của chủ dự án.
- Trả lời chủ dự án bằng tiếng Việt, nói rõ cái gì chưa kiểm.

## 4. Kế hoạch còn lại (theo thứ tự)

1. **11c1**, rồi **11c2**: giao đề đã soạn.
2. **Bước 12**:
   - Bảng demo (`apps/web/src/demo/DemoDock.tsx`) gọi sim-world thật. Sau reset hộp thư trống, kịch bản gửi từng cái, agent xử lý trực tiếp (quyết định 5A).
   - Xóa `apps/web/src/sandbox` và mọi import: `main.tsx`, `api/{decisions,invoices,operations,queries}.ts`, `components/{Decision,DocumentView,Evidence,RightPane,Sidebar,StepUp}.tsx`, `demo/DemoDock.tsx`. `Decision.tsx` có cặp `Sandbox*`/`Real*`; hai nơi đang gọi đều truyền `remoteOnly`.
   - Bật lại test `fixme`/`skip` trong `apps/web/e2e`.
   - Màn đăng nhập chỉ hiện Lan (0901000001) và Cường (0901000020), giữ nguyên tài khoản seed (6C).
   - Reset đầy đủ (**hỏi trước**): dọn 8 lệnh Gate mồ côi (46.199.395đ, "Chưa biết nhà cung cấp"), hội thoại thử, khoản chi thử "Cô Ba 150.000đ".
   - Ký/gỡ quy tắc chi và duyệt lô **thật** trên stack.
   - Agent kiểm so **toàn bộ** baseline F1–F13.
3. **Console MoMo** (4A, [problem-definition §6c](../01-requirements/problem-definition.md), [console-api.md](../05-api/console-api.md)): luồng cảnh báo, case đơn giản, cảnh báo chéo (1 người), kill switch (1 người bật, 2 người gỡ), tra bằng chứng có mã ticket. **Chưa có** service `console-api` trong compose, chưa có `contracts/openapi/core-console.yaml`; `apps/console` đang chạy sandbox. Thiếu thời gian thì làm cảnh báo chéo trước.
4. **Kiểm cuối** + backlog (mục 6).

### Quyết định đã chốt cho phần nối (29/11)

Bots: chỉ liệt kê · PDF/ảnh: route nhập tay + form nhỏ · Console bản tối thiểu · Giữ tài khoản seed, đăng nhập hiện 2 · Codex không mạng, bắt buộc test HTTP với DB giả · Thống kê: code tính, hiện ngay, kèm nút "Nhờ trợ lý nhận xét" · "Chi" = tiền thực trả theo ngày trả, gồm cả Gate và khoản trả trước khi dùng app, ghi nhãn nguồn · "Chờ duyệt" và "bị chặn" là hai số riêng · Lọc theo hạn trả + danh sách mặt hàng tăng giá · Duyệt lô: mọi hóa đơn xanh chờ duyệt · Truy vết hóa đơn do code dựng (`GET /m/invoices/{id}/trace`) · Ghi chú "Tải lên X" trong chat: làm sau, **không bỏ**.

## 5. Cách kiểm

Cổng (bước 2 của vòng lặp), chạy từ gốc repo:

```bash
make contracts
systemd-run --user --scope -q -p MemoryMax=8G -p MemorySwapMax=0 timeout 590 make test   # gồm test Postgres, cần Docker
git diff --check
cd apps/web
npx tsc -b --noEmit
npm run lint          # đang có 11 cảnh báo cũ, không được thêm
npx vitest run --maxWorkers=6
npx playwright test --workers=2   # cần stack đang chạy; 3 worker hay lỗi giả vì backend chậm
```

- e2e ghi video; thiếu ffmpeg của Playwright thì đặt `PLAYWRIGHT_BROWSERS_PATH` vào thư mục có `ffmpeg-1013/ffmpeg-linux` là symlink tới `ffmpeg` hệ thống. Cấu hình dùng Chrome của máy.
- Test `mandate reads live limits and rules` từng lỗi một lần khi chạy song song (màn còn "Đang tải" sau 5 giây), chạy riêng thì đạt.
- Rebuild **không** reseed (bắt buộc `--no-deps`, nếu không `core-migrate` nạp lại dữ liệu):

```bash
C="docker compose --env-file .env -f infra/docker-compose.yml"
$C build gate internal-api merchant-api agent-worker
LLM_MODE=live $C up -d --no-deps gate internal-api merchant-api agent-worker
curl -s --retry 30 --retry-delay 1 --retry-all-errors -o /dev/null -w "%{http_code}\n" http://localhost:8001/m/readyz
```

- `.env` đang để `LLM_MODE=replay`; chạy thật thì đặt biến như trên. Đổi hẳn `.env` là quyền chủ dự án. Model lấy từ `ModelConfig`; sửa prompt/skill/schema thì cassette replay phải ghi khóa lại.
- Nghiệm thu hỏi đáp bằng model thật (bắt buộc khi đổi công cụ/agent; test với LLM giả đã bỏ sót nhiều lỗi): `python3 docs/handoff/tools/ask_chat.py`.
- Soi bộ lọc chữ: `cd apps/web && node ../../docs/handoff/tools/display_text_probe.mjs`.
- DB: `$C exec -T postgres psql -U paymatch -d paymatch`. `core.conversation_messages` xếp theo `seq` (`created_at` theo đồng hồ demo); `core.tool_calls`; `core.payables`; `ledger.payment_intents`, `ledger.ledger_entries`.
- Tài khoản demo (mật khẩu `demo1234`): Lá Xanh chủ 0901000001, kế toán 0901000002, quản lý quán 0901000019; Bếp Phố Xanh chủ 0901000020.
- Đồng hồ demo đứng ở 26/11/2026; "hôm nay" phải lấy từ backend (`GET /m/business-clock`), không lấy ngày máy.
- Mẫu đề cho agent kiểm: [verifier-brief.md](verifier-brief.md).
- Baseline: ảnh và video không nằm trong repo. Tạo lại: `git worktree add ../paymatch-baseline 78ecefb`, cài web, `npx playwright test baseline- --workers=1` (bản sandbox, không cần backend).

## 6. Backlog (không chặn, sửa ở cuối)

- Đồng hồ máy nhảy sau khi ngủ thì ô gõ im đến khi focus lại; tải lại sau khi hết phiên về trang giới thiệu, không báo.
- "Ẩn thông báo" có thể làm bản nháp chat không mở lại được; chat hóa đơn có ngữ cảnh dài phải cuộn mới thấy ô nhập.
- Chặn hàng chờ có thể chèn câu phân biệt vào câu trả lời không hỏi số dư; câu trả lời điện nước còn gượng.
- Chữ như "blocked", "red" còn sót trong văn tự do; chi tiết lỗi backend lộ từ trạng thái thô (`merchant_api.py`).
- Lỗi mạng khi tạo mã xác nhận ghi "Không tải được dữ liệu".
- Panel thanh bên có thể không mở lại nếu rê chuột ngay lúc đang đóng.
- Câu trả lời treo "đang chờ" nếu mọi worker chết; job `report` còn là stub.
- Công nợ cũ hiện giờ "15:00:00" vô nghĩa; "Email · ·"; công nợ cũ không có trang chi tiết.
- e2e báo cáo (`baseline-09`) chập chờn khi chạy 2 worker, chạy riêng thì đạt.
- Từ 11b: "đ" sau số tiền dòng hàng; thẻ HTML trong XML độc hại bị bỏ; bot còn viết mã thô (`BLOCKED_INVOICE`, `amount_vnd`); hai hóa đơn thử của Sonnet và e2e còn trong DB (dọn khi reset).
- Test web thỉnh thoảng lỗi do thời gian khi máy thiếu RAM; manifest plugin lệch `default_bots`.
- Chưa có nguồn thật nên đã bỏ: con số tiết kiệm, "số dư sau" từng khoản, doanh thu dự báo.
- Từ 11a: mã lạ chưa có nhãn (ví dụ `NEW_THING_X`) hiện nguyên văn; "Gate", "blocked" còn trong lời trợ lý; bấm "Nhờ trợ lý nhận xét" nhiều lần xếp nhiều nút "Quay lại bản nháp"; lỗi 400 khi đã đổi pane thì quay lại không thấy; cảnh báo "yêu cầu cũ" không tắt được; câu "ngày thứ bảy" dễ hiểu nhầm; panel dòng tiền ở thanh bên không hiện khoản bị chặn (giống baseline); chưa kiểm được "Hôm qua" trên dữ liệu thật.

## 7. Việc còn mở

- Eval 36 ca × 3 cấu hình thuộc phạm vi v1 nhưng **không** nằm trong kế hoạch nối.
- v2 (chat dẫn dắt ngày làm việc), câu hỏi nghiệp vụ Q1–Q3 ([problem-definition §8](../01-requirements/problem-definition.md)), thiết kế lại phần đọc chữ hóa đơn bằng regex (`parse_pack_qty`), kiến trúc prompt: chờ sau v1.
- `GET /m/bots` đang mở cho quản lý quán (đã báo chủ dự án).
- Nhánh này chưa gộp `origin/main` (main mới hơn một PR chỉ sửa BRD).
