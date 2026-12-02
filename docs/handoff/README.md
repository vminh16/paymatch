# Bàn giao: nối web vào backend thật (cập nhật 01/12/2026, sau bước 12 và Console C3)

Hạn: **03/12/2026**, demo chạy đúng quan trọng hơn nhiều tính năng. Nhánh: `feat/web-merchant-ui`. Đọc [AGENTS.md](../../AGENTS.md) trước.

## 1. Việc đang làm

Yêu cầu gốc của chủ dự án (28/11):

> "sửa toàn diện hết để UI khớp với backend theo đúng lộ trình đã vạch ra, chưa tối ưu prompt hay v2 gì cả, tập trung hoàn thiện nốt cho tôi phần nối, đảm bảo agent chạy thật, không mock, xóa hết data mock, gội lại thành 1 hoặc 2 account sau khi nối xong."

Phần nối web v1 đã xong (01/12, `feat/web-merchant-ui` đã push). Còn lại trước demo: dọn backlog lộ mã, tập dượt (mục 4). Sau v1: kế hoạch ở [mục 4a](#4a-kế-hoạch-sau-khi-nối-xong-eval--prompt--memory--v2).

**Nhật ký 30/11–01/12** (đã làm gì, review tìm ra gì, vì sao chọn như vậy): [log-30-11-01-12.md](log-30-11-01-12.md).
**Nhật ký 01/12–02/12** (T18, T19, T20, T15, kết quả e2e, việc còn mở): [log-01-12-02-12.md](log-01-12-02-12.md).

## 2. Trạng thái

| Bước | Nội dung | Trạng thái |
|---|---|---|
| 0–9 | Baseline, đăng nhập, hóa đơn + SSE, hàng chờ, tải lên, duyệt/OTP, chi/hủy/điều tra lại, đổi tài khoản, cọc tạm giữ, quy tắc chi + duyệt hàng loạt | Đã commit |
| 10a–10d | Hội thoại, job hỏi đáp chạy model thật, giao diện chat, công cụ thống kê trung thực | Đã commit (đến `32f63d1`) |
| **11a** | Các màn tiền: ví, chi ngoài hóa đơn, tóm tắt ngày, thống kê, lịch sử, dòng tiền | Đã commit 30/11 (sau 3 vòng Sonnet) |
| 11b | Xem chứng từ gốc + nhập tay cho PDF/ảnh | Đã commit 30/11 (3 vòng Sonnet, 9 lượt Codex: lỗi chủ yếu chỉ lộ với DB thật và test kịch bản agent) |
| 11c1 | Truy vết hóa đơn (`GET /m/invoices/{id}/trace`, do code dựng) | Đã commit 30/11 (2 vòng Sonnet; sửa tận gốc giờ bắt đầu điều tra lấy theo đồng hồ DB thay vì đồng hồ nghiệp vụ, migration 015) |
| 11c2 | Mua hàng, bỏ nốt chỗ đọc sandbox ở màn thật (quyết định 1A) | Đã commit 30/11 (`d019fe1`) |
| 12a | Bảng demo gọi sim-world thật, reset đầy đủ cả Gate (dấu DB demo, kiểm lệnh đang chi trước), luật thư "liên quan" có căn cứ | Đã commit 30/11 (`6be571a`) |
| 12b | Xóa sandbox web, e2e chạy thật tuần tự, đăng nhập chỉ Lan/Cường, F7 gắn PO (cùng quán, đúng số cọc), F12 kịch bản đổi TK thật + luật "code phân xử", sửa chọn job mới nhất khớp Gate | Đã commit 01/12 (`be23b07` … `352137b`) |
| Console C1–C3 | Phiên nhân viên, cảnh báo, cảnh báo chéo, kill switch hai người, case, chặn cứng, tra bằng chứng CSKH, nhật ký truy cập | Đã commit (`5b98c59`, `6e8b413`, `da99c20`). Trang Nền tảng (§6) và Sự cố (§7) vẫn là lộ trình |
| V2a | Lát v2 "Hôm nay có gì?": tab nguồn vào, tóm tắt ngày do code tính, tool `daily_digest` (P1–P5 đã chốt) | Đã commit 01/12 (`3126744`, `d48d88c`) |
| Kiểm cuối | Bản tích hợp `7de4d80`: e2e 58/58 trên stack thật, Sonnet so F1–F13 + console + V2a, 6 lỗi chặn đã sửa | Xong 01/12; còn backlog (mục 6) và tập dượt |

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

("Tôi" là người điều phối.) Không đạt thì quay lại bước 1; không bỏ bước 3. Việc nhỏ người điều phối tự sửa được (xem dưới), nhưng vẫn đi đủ bước 2–4.

**Luôn có một agent dùng thử app sau mỗi thay đổi** (chủ dự án, 30/11). Test đạt chưa đủ: agent kiểm (Sonnet, chỉ đọc, đề theo [verifier-brief.md](verifier-brief.md)) phải mở app thật trên trình duyệt, đăng nhập đủ vai, bấm như người dùng, so hai mốc (mục dưới), rồi mới commit. Áp dụng cho cả việc prompt và agent về sau: sửa prompt thì agent kiểm hỏi thật trên app và đọc câu trả lời.

- **Codex sửa code** (29/11: "Tạm dừng đi, giờ chỉ dùng codex sửa code th"). Không giao subagent khác, kể cả khi hết quota. Model `gpt-6.1-sol`, suy luận `medium` (sửa test nhỏ: `low`). Không dùng `gpt-6.1-terra`.
- **Việc nhỏ người điều phối tự sửa** (30/11: "Cái nào nhỏ thì bạn tự sửa luôn để tăng tốc độ triển khai"): sửa chỉ ở test, hoặc vài dòng trong một file với nguyên nhân rõ (nhãn, điều kiện, locator, import). Việc lớn hay xuyên tầng (route mới, contract, migration, UI nhiều file) vẫn giao Codex. Bản tự sửa vẫn qua đủ cổng, test Postgres, e2e và Sonnet (nếu đụng UI). Không sửa khi Codex đang chạy trên cùng cây làm việc.
- Người nhận không có Codex hoặc muốn làm cách khác: **hỏi chủ dự án trước**.
- **Hết quota tuần của Codex: báo chủ dự án ngay** để họ reset, đừng chỉ ngồi chờ. Xem mức dùng ở file rollout mới nhất trong `~/.codex/sessions`, trường `rate_limits` (`primary` = 5 giờ, `secondary` = tuần). Một đợt lớn tốn khoảng 7–10% quota tuần, mỗi lượt sửa thêm 2–5%.
- **Làm tuần tự**, không chạy song song nhiều luồng.

### Luật chặn commit (phương án A)

Một lỗi do agent kiểm tìm ra chỉ chặn commit nếu: hiện nội dung **sai hoặc gây hiểu nhầm**, đụng **tiền hoặc bảo mật**, làm người dùng **kẹt** (hoặc không xem/khôi phục được kết quả), hoặc là thứ **thay đổi này vừa làm hỏng**. Lỗi thẩm mỹ, góc hẹp vào backlog, sửa một lượt ở cuối. **Tối đa 2 vòng** Sonnet mỗi đợt; vòng 2 chỉ kiểm lại lỗi đã báo.

### Luật trải nghiệm (quan trọng nhất)

Nguyên tắc chung của chủ dự án: **"làm người dùng thấy rõ ràng, minh bạch và tiện nhất có thể"**. Dùng nó để chốt các lựa chọn nhỏ.

| Luật | Cụ thể | Đã từng vỡ ở |
|---|---|---|
| **Không hiện mã** | Nghiêm cấm tag, mã lý do, id (ULID), tên tool/bot nội bộ, enum, mã lỗi, thẻ XML trên màn hình, kể cả trong câu trả lời của model, bảng, tooltip, CSV, thông báo lỗi. Chặn bằng code, không chỉ bằng prompt | `invoice_account_match`, "mức độ green", "NBan", tên file `bill_01M88…xml` |
| **Không viết lại dữ liệu thật** | Bộ lọc mã không được đổi tên công ty, email, tên file, tên hàng, chữ người dùng gõ, thư, ô CSV. Không đoán theo hình dạng chữ | bộ lọc đổi "Gate Foods", ẩn tên file người dùng đặt |
| **Số và câu chữ phải đúng** | Mọi con số, trạng thái, câu chữ lấy từ backend. Đang tải hay lỗi không bao giờ hiện 0 hay "không có". "Hôm nay" theo đồng hồ backend | tự chi 0đ, "bị chặn 0đ", ngày theo máy |
| **Không làm hỏng UI** | Không xóa, ẩn, đổi tên phần tử đang có nếu đề không yêu cầu. Mất phần tử có nguồn dữ liệu thật là hỏng. Màn không định đổi phải giống hệt bản trước | mất biểu đồ, thanh hạn mức, nút Thủ quỹ |
| **Giữ hiệu ứng** | Giữ JSX và Motion của baseline (trượt pane, rail, dòng thời gian điều tra, "Đang chi" → "Đã chi", spotlight). Không để màn trắng khi tải lại nền | màn tiền trắng mỗi lần refetch |
| **Không để người dùng kẹt** | Lỗi có nút thử lại; ghi không rõ kết quả thì nói thật và thử lại cùng Idempotency-Key; chữ đang gõ không mất; bước tiếp theo luôn cách một cú bấm | form chi khóa cứng khi 5xx, nháp bị mất |
| **Có bằng chứng** | Mọi khẳng định kèm nguồn đọc được (chứng từ nào, nguồn nào, lúc nào); bấm vào mở đúng chỗ | |
| **Bố cục** | 900–1920 px, pane phải mở: không cuộn ngang, tiền và nhãn không vỡ, chỉ vùng định sẵn được cuộn (không dùng `scrollIntoView`) | |
| **Phân quyền** | Nút chỉ hiện cho vai docs cho phép (chủ chuỗi, kế toán, quản lý quán); thử đủ ba vai | kế toán thấy nút duyệt |
| **Agent thật** | "Giao diện thật, backend thật", agent chạy model thật, không mock. Chấp nhận agent chậm; quan trọng là **đúng** và hiểu luồng | |

- Checklist cho mỗi màn: [UI-checklist.md](tasks/UI-checklist.md) (dán vào mọi đề có UI).

### Không chắc thì hỏi lại

Chủ dự án muốn được hỏi thay vì đoán. Hỏi khi: docs và code lệch nhau; một lựa chọn đổi nghiệp vụ, tiền, quyền, dữ liệu hiển thị; cần thêm dependency; sắp reset, xóa dữ liệu, push; định bỏ hay đổi một phần tử UI; định vượt một luật ở đây (ví dụ thêm vòng kiểm thứ 3). Cách hỏi: nêu bối cảnh ngắn, 2–3 phương án rõ ràng, mỗi cái kèm hệ quả, ghi phương án đề xuất; giải thích vì sao không tự quyết được. Câu trả lời ghi vào docs (bảng quyết định) để khỏi hỏi lại. Lựa chọn nhỏ có mặc định rõ thì tự chốt theo nguyên tắc chung và **báo lại** cho chủ dự án biết.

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
- Không thêm dòng attribution vào commit/PR. Push thì hỏi trước (lần push 30/11 do chủ dự án yêu cầu).
- Bản nháp **chưa duyệt**, đã đưa lên repo để làm phần prompt và v2 (30/11), không được dùng như spec: `docs/03-agents/prompt-architecture-draft.md`, `services/agent-runtime/prompts/business_context.md`, `plugins/bots/*/role.md`, `docs/01-requirements/v2-plan.md`. Runtime chưa đọc `business_context.md` và `role.md`.
- Lệnh nặng giới hạn RAM 8 GB (máy 15 GB, không swap, đã từng crash); kiểm RAM trống, không để tiến trình rác; không tắt phiên/daemon khác của chủ dự án.
- Trả lời chủ dự án bằng tiếng Việt, nói rõ cái gì chưa kiểm.

## 4. Kế hoạch còn lại (theo thứ tự)

Đã xong 11c2, bước 12, Console C1–C3, lát V2a và kiểm cuối (xem mục 2 và [nhật ký](log-30-11-01-12.md)). Còn lại trước demo 03/12:

1. **Dọn backlog lộ mã hoặc lỗi hiện trên màn demo** (mục 6): chữ thô trong câu trả lời trợ lý, giờ "15:00:00", 404 `adjustment-request`, chữ `[?]` trong câu trả lời "Hôm nay"; `GET /m/bots` cho quản lý quán (mục 7).
2. **Tập dượt** theo [sandbox-demo.md](../04-data/sandbox-demo.md); kiểm nốt trên trình duyệt: OTP nhập sai, TRAP_01 (quẹt thẻ ảo), các hiệu ứng E1–E45.
3. **Chờ chủ dự án quyết:** `EDGE_THREE_WAY_SHORTAGE` ra đỏ vì Zalo giả của BRD_02 đến từ cùng SĐT NCC; thiết kế an toàn hơn cho luật F12 (rủi ro còn lại ghi ở [agent-runtime.md](../03-agents/agent-runtime.md) và dòng T12d).
4. Nếu còn giờ: eval nhỏ khoảng 10 ca BRD để có số liệu khi thuyết trình.

Cách bật stack tích hợp: như mục 5, nhưng lần đầu trên phiên bản này chạy `docker compose ... down -v` một lần (dấu DB demo và migration 016–018); `LLM_MODE=live` khi chạy agent thật. Console chạy ở cổng 8002, đăng nhập bằng 2 tài khoản nhân viên trong `services/sim-world/data/demo/identity.json`.

## 4a. Kế hoạch sau khi nối xong: eval → prompt → memory → v2

Thứ tự do người điều phối đề xuất, **chưa được chủ dự án duyệt**: hỏi lại trước khi bắt đầu mỗi giai đoạn. Mỗi giai đoạn vẫn theo vòng lặp và luật ở mục 3: docs trước, test đi kèm, agent dùng thử app, đạt mới commit.

| # | Giai đoạn | Làm gì | Đầu vào | Cần chủ dự án chốt | Xong khi |
|---|---|---|---|---|---|
| E | **Eval làm thước đo** (thuộc phạm vi v1) | Dựng `make eval` (đang là `TODO`; `eval/cases`, `eval/cassettes` trống): 36 ca điều tra × 3 cấu hình (1 agent / + khóa cứng / đầy đủ) + khoảng 20 câu hỏi đáp có đáp án số. Báo đúng/sai theo từng ca, từng bot. Đưa script ghi lại cassette vào repo | [repo-and-testing.md](../02-architecture/repo-and-testing.md) (MT1–MT6), `services/sim-world/data/demo/demo_scenarios.json` (`expected_severity`, `expected_reason_codes`) | Có làm trước demo 03/12 không, hay để sau | Có điểm số gốc trước khi sửa prompt |
| P | **Tối ưu prompt** | Theo bản nháp [prompt-architecture-draft.md](../03-agents/prompt-architecture-draft.md) §6: (1) lớp kiểm tất định trong code (trùng hóa đơn theo id tin cậy, VAT, hạn mức, khớp tài khoản), (2) contract + DB + seed (`role_md`, metadata skill, `skills_used`), (3) runtime ghép 4 lớp prompt: khung an toàn → bối cảnh nghiệp vụ → vai → danh mục skill, skill nạp khi cần (`load_skill`), (4) viết lại 11 skill, dọn `safety_frame.md` §3b, (5) ghi lại cassette, `make test`, `make eval` | Bản nháp, `business_context.md`, `plugins/bots/*/role.md`; ghi nhớ của chủ dự án: system prompt mang hiểu biết nghiệp vụ của từng vai, skill chỉ phụ trợ, kiểm tất định để trong code | Duyệt bản nháp; Q1 (mua ít hơn tháng trước là ý định người mua, không phải bất thường); Q2 (luật tự chi chi tiết) trong [problem-definition §8](../01-requirements/problem-definition.md) | Điểm eval không tụt ở ca nào, tăng ở ca sai; agent kiểm hỏi thật trên app thấy câu trả lời đúng, không lộ mã |
| T | **Đọc chữ hóa đơn** | Thay regex rải rác (`parse_pack_qty` trong `core/tools/domain/calculations.py`, đang đánh dấu `shortcut:`) bằng một thiết kế chung: trường XML trước (`DVTinh`, mã hàng ↔ SKU hợp đồng), `pack_spec` có cấu trúc, một bộ tách chữ duy nhất có test trên mọi dòng demo | [tools.md](../03-agents/tools.md) ("chưa chốt") | Duyệt thiết kế trước khi code; dòng chỉ ghi "Thùng" không có số thì xử lý sao | Không còn cảnh báo sai giá/quy cách trên dữ liệu demo |
| M | **Memory** | Ngữ cảnh phiên trước (v2 P5: lịch sử hội thoại + kết quả điều tra). Sau đó memory dài hạn theo [agent-lifecycle-and-memory.md §2](../03-agents/agent-lifecycle-and-memory.md): bảng `bot_memories`, bot chỉ đề xuất qua `Finding.memory_proposals`, **người xác nhận** mới lưu (chống đầu độc), đọc qua tool chỉ-đọc theo bot + tenant; memory chỉ được tăng mức nghi ngờ hay thêm ngữ cảnh, không bao giờ là nguồn của tài khoản, giá, lý do hạ màu | Docs memory (lộ trình) | Phạm vi memory cho demo; ai xác nhận đề xuất | Test bất biến: memory không hạ màu, không đổi tài khoản |
| V | **v2: đội kế toán làm cùng người dùng** | Luồng một ngày dẫn bằng chat: thu thập → điều phối "N hóa đơn, phân tích nhé?" → phân tích có tiến trình → tự chi phần an toàn (code chọn, Gate kiểm lại) → báo cáo kèm biểu đồ → duyệt phần còn lại → điều tra. Thứ tự đề xuất trong [v2-plan.md §7](../01-requirements/v2-plan.md) | v2-plan.md (bản nháp ghi nhận 28/11) | P1–P5 (chủ dự án đã chọn "cần bàn lại"); vạch cắt khi hết giờ | Từng phần có contract, docs và dòng quyết định riêng |
| Q | **Đội kế toán đầy đủ** (sau v2) | Kiểm toán định kỳ (đối soát cuối tháng, VAT đầu vào), lập kế hoạch chi theo dòng tiền, kế hoạch nhập hàng, chấm điểm nhà cung cấp | Q3 trong problem-definition §8 | Có làm không, thứ tự | |

Gợi ý: làm E trước P, vì không có điểm eval thì không biết sửa prompt làm tốt lên hay tệ đi. Agent chạy chậm không sao; quan trọng là kết luận đúng và hiểu luồng.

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

- Demo live dùng `LLM_MODE=live`, `LLM_BASE_URL=https://proxy.loanhviet.dev/v1` và khóa API của VM trong `.env`. CLIProxyAPI trên máy local dùng để đăng nhập OAuth, sau đó đồng bộ xác thực lên VM. Model `gpt-6-luna` lấy từ `ModelConfig`; sửa prompt/skill/schema thì cassette replay phải ghi khóa lại.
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
- e2e chập chờn khi chạy 2 worker, chạy riêng thì đạt: báo cáo (`baseline-09`), tải PDF (`baseline-07`, 412 khi agent cập nhật hóa đơn đúng lúc lưu).
- Từ kiểm cuối 01/12: ô "Mã ngân hàng" khi đổi TK là chữ tự do (người dùng phải biết mã); panel "Nhập hàng" lúc mở hiện "Đang tải"; nhãn kill switch ẩn danh khó đọc; chữ `[?]` trong câu trả lời "Hôm nay"; nút duyệt hàng loạt mờ không giải thích khi không có hóa đơn đủ điều kiện; ở 900 px header chat bị cắt chip hóa đơn.
- Test chập chờn: BRD_05 đôi khi vàng (`PAYEE_VERIFICATION_REQUIRED` do bot nghi ngờ không trích dẫn, cần giai đoạn P); test "daily summary" ở spec 09 phụ thuộc thứ tự khi chạy cả bộ (chạy riêng đạt).
- Từ 11c1: tờ trình hóa đơn PDF còn hiện tên bot dạng mã "Fraud-control"; chữ "(shrinkflation)"; lỗi 404 `adjustment-request` trên màn hóa đơn (có từ trước); các lần điều tra chạy trước migration 015 lưu giờ bắt đầu theo giờ máy (hết sau reset demo).
- Từ 11b: "đ" sau số tiền dòng hàng; thẻ HTML trong XML độc hại bị bỏ; bot còn viết mã thô (`BLOCKED_INVOICE`, `amount_vnd`); hai hóa đơn thử của Sonnet và e2e còn trong DB (dọn khi reset).
- Test web thỉnh thoảng lỗi do thời gian khi máy thiếu RAM; manifest plugin lệch `default_bots`.
- Chưa có nguồn thật nên đã bỏ: con số tiết kiệm, "số dư sau" từng khoản, doanh thu dự báo.
- Từ 11a: mã lạ chưa có nhãn (ví dụ `NEW_THING_X`) hiện nguyên văn; "Gate", "blocked" còn trong lời trợ lý; bấm "Nhờ trợ lý nhận xét" nhiều lần xếp nhiều nút "Quay lại bản nháp"; lỗi 400 khi đã đổi pane thì quay lại không thấy; cảnh báo "yêu cầu cũ" không tắt được; câu "ngày thứ bảy" dễ hiểu nhầm; panel dòng tiền ở thanh bên không hiện khoản bị chặn (giống baseline); chưa kiểm được "Hôm qua" trên dữ liệu thật.

## 7. Việc còn mở

- Eval 36 ca × 3 cấu hình thuộc phạm vi v1 nhưng **không** nằm trong kế hoạch nối.
- v2, Q1–Q3, đọc chữ hóa đơn, kiến trúc prompt, memory: xem kế hoạch mục 4a.
- `GET /m/bots` đang mở cho quản lý quán (đã báo chủ dự án).
- Đã gộp `origin/main` (01/12).
- Luật F12 "code phân xử" có rủi ro còn lại đã biết (TK lạ viết tách nhóm ghép qua dấu phẩy); bật cho demo theo quyết định chủ dự án 01/12, cần thiết kế lại sau demo.
- Branch phụ chỉ ở máy người điều phối, không push (nội dung đã nằm trong nhánh này): `loanhviet/t12b`, `loanhviet/console`, `loanhviet/v2-today`, `loanhviet/integration`.
