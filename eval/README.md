# PayMatch Baseline Eval (`eval/`)

Harness đánh giá baseline cho PayMatch Phase 2 (Mốc A1). Tận dụng trực tiếp kịch bản `sim-world` thực và bộ 6 ca BRD §14, bổ sung bộ hỏi đáp có đáp án số + trích dẫn và bộ đa lượt kiểm tham chiếu/hỏi lại, chấm theo MT1–MT6 của BRD.

## 1. Nguồn dữ liệu thực

- Kịch bản điều tra runtime (51 ca gồm `brd_14`, `scam`, `tax_edge`, `xml_edge`, `ops_edge`, `trap`, `prompt_injection`): `services/sim-world/data/demo/scenarios.json`
- Metadata kịch bản (tenant, store, vendor, số tiền, số hóa đơn): `services/sim-world/scripts/demo_scenarios.json`
- Danh sách tenant/tài khoản demo cho lớp bảo vệ live: `services/sim-world/data/demo/manifest.json`, `services/sim-world/data/demo/identity.json`, `services/sim-world/data/demo/core_seed/tenant_and_stores.json`
- Cassette ReplayLLM có sẵn cho 6 ca BRD §14: `services/agent-runtime/tests/cassettes/brd14/` (có thể ghi đè bằng `--cassettes-dir` hoặc đặt cassette vào `eval/cassettes/`)
- Bộ ca hỏi đáp (15 ca): `eval/cases/qa_cases.json`
- Bộ ca hội thoại đa lượt (10 ca): `eval/cases/multiturn_cases.json`

## 2. Chế độ chạy & Nguyên tắc không tạo baseline giả

| Chế độ (`--mode`) | Chạy gì | `is_live_baseline` | Dùng khi |
|---|---|---|---|
| `replay` *(mặc định của `make eval`)* | Chạy graph `agent-runtime` thật (`AgentWorker` + `ReplayLLM`) qua cassette offline, không gọi mạng hay LLM thật | `false` | Kiểm ổn định harness và 6 ca BRD §14 mà không chạm stack đang chạy |
| `snapshot` | Chấm file JSON observation đã ghi sẵn (`--snapshot-file`) cho cả điều tra, hỏi đáp, đa lượt và nhiều cấu hình | `false` | Chấm lại snapshot từ lần chạy live (`--save-snapshot`) hoặc test hồi quy offline |
| `live` | Gọi HTTP thật qua API hiện có (`/sim/*` và `/m/*`) trên một stack demo riêng do người chạy chỉ định | `true` | Thu thập **baseline LLM thật** trước/sau khi đổi prompt, skill, rewrite hoặc model |

> Báo cáo luôn ghi rõ `source_mode` và `is_live_baseline`. Kết quả `replay` và `snapshot` không bao giờ được gắn nhãn là baseline LLM live.

## 3. Bộ ca (`--suite`)

- `brd6` *(mặc định)*: 6 ca ưu tiên BRD §14 (`BRD_01`..`BRD_06`), kèm kỳ vọng từng bot và kênh thanh toán (`bank_transfer` cho `BRD_01`, `virtual_card` cho `BRD_05`).
- `investigate_36`: 36 ca điều tra (26 ca chạy được ngoài prompt injection + 10 ca prompt injection đại diện).
- `sim_all`: Toàn bộ 51 ca trong `services/sim-world/data/demo/scenarios.json` (các ca không phải hóa đơn như `TRAP_01_CARD_MISUSE`, `SCAM_CEO_ZALO_CLONE` và ca cần Console `TRAP_02_CROSS_ALERT_TENANT_B` được đánh dấu rõ ràng `not_run` kèm lý do).
- `qa`: 15 ca hỏi đáp có kỳ vọng số (hỗ trợ định dạng tiền/số Việt Nam và bắt buộc mỗi giá trị khớp `citations[].values` đúng chuẩn merchant), kiểm định danh đối tượng qua `citation.source.open.id`/typed refs, không có `[?]`/`unverified_values`, không lộ mã nội bộ và cách ly quyền quản lý quán.
- `multiturn`: 10 ca đa lượt kiểm tham chiếu định danh có kiểu (`citation.source.open.id`/typed refs cho `hóa đơn đó`, `cái đầu tiên`, đổi ngữ cảnh — thiếu dữ liệu ground-truth sẽ báo thiếu thay vì dùng chữ chung để pass), chỉ chấm đạt clarification khi thật sự hỏi lại làm rõ, cách ly quyền quản lý quán và không tự sinh hành động ghi/duyệt ngoài ý định.
- `priority`: `brd6` + `qa` + `multiturn` (31 ca ưu tiên).
- `all`: `sim_all` + `qa` + `multiturn` (76 ca).

## 4. Khả năng cấu hình hiện tại (Ranh giới 3 cấu hình)

| Cấu hình (`--config`) | `live` | `replay` | `snapshot` | Ghi chú ranh giới |
|---|---|---|---|---|
| `full_system` | Có | Có | Có | Đội multi-agent + khóa cứng Core/Gate hiện có qua API `/m/*` và `/sim/*` |
| `single_agent` | Chưa hỗ trợ (`not_run`) | Chưa hỗ trợ (`not_run`) | Có | API merchant/internal và `agent-runtime` hiện chưa có cờ tắt kiến trúc multi-agent mà không sửa runtime/contracts |
| `single_agent_with_hard_gates` | Chưa hỗ trợ (`not_run`) | Chưa hỗ trợ (`not_run`) | Có | Tương tự; chỉ chấm được nếu nạp snapshot thu từ thực nghiệm ngoài |

Khi gọi `--config single_agent` ở chế độ `live` hoặc `replay`, harness **không giả lập kết quả**: mọi ca được đánh dấu `not_run` (`CONFIG_UNAVAILABLE_IN_API`) và trả exit code `4` (`NOTHING_EXECUTED`) nếu không có ca nào thực chạy.

## 5. Bảo vệ môi trường & Bảo mật đầu ra

1. **Không bao giờ chạm stack demo đang dùng theo mặc định.** Chế độ `live` bắt buộc đồng thời:
   - `--allow-live` (hoặc `EVAL_ALLOW_LIVE=1`),
   - `--merchant-url` và `--sim-url` tường minh (không có default trỏ về cổng 8001/8200),
   - host loopback (`localhost`, `127.0.0.1`, `::1`) trừ khi truyền thêm `--allow-remote-demo`.
2. **Xác minh đúng dữ liệu demo trước khi gửi bất kỳ ca nào:**
   - `GET /sim/readyz` phải trả `status="ready"` và `dataset="demo"`,
   - `GET /m/readyz` phải trả `status="ready"`,
   - đăng nhập tài khoản demo và kiểm tra `GET /m/me` có `tenant_id` và `tax_id` nằm trong `services/sim-world/data/demo/manifest.json` và `tenant_and_stores.json`.
3. **Không tự reset dữ liệu:** `/m/demo:reset` chỉ chạy khi có đủ cả `--reset-demo` và `--confirm-reset`.
4. **Che giấu dữ liệu nhạy cảm:** Toàn bộ JSON report, snapshot lưu ra và thông báo lỗi đều đi qua `redact_data()` / `redact_text()`, loại bỏ JWT, Bearer token, `LLM_API_KEY*`, `X-Service-Key`, mật khẩu, OTP và giá trị biến môi trường nhạy cảm.

## 6. Câu lệnh sử dụng

### Chạy offline replay 6 ca BRD (mặc định của `make eval`)

```bash
make eval
```

Xuất báo cáo JSON ra tệp (nên ghi vào `/tmp/` hoặc đường dẫn tạm ngoài Git):

```bash
make eval EVAL_ARGS="--suite brd6 --output /tmp/paymatch-replay-brd6.json"
```

### Chạy live trên stack demo riêng (chỉ dùng cổng stack riêng, không gọi stack demo đang dùng)

```bash
make eval EVAL_ARGS="--mode live --allow-live \
  --merchant-url http://127.0.0.1:18001 \
  --sim-url http://127.0.0.1:18200 \
  --suite brd6 \
  --model-label gpt-6-luna \
  --output /tmp/paymatch-live-brd6.json \
  --save-snapshot /tmp/paymatch-live-brd6-snapshot.json"
```

Đo độ dao động của `BRD_05_POS_SOFTWARE_12M` qua 5 lượt lặp (`:reinvestigate`):

```bash
make eval EVAL_ARGS="--mode live --allow-live \
  --merchant-url http://127.0.0.1:18001 \
  --sim-url http://127.0.0.1:18200 \
  --suite brd6 --case BRD_05_POS_SOFTWARE_12M --repeat 5 \
  --model-label gpt-6-luna \
  --output /tmp/paymatch-live-brd05-r5.json"
```

Chạy bộ ưu tiên gồm 6 ca BRD + 15 ca hỏi đáp + 10 ca đa lượt trên stack riêng:

```bash
make eval EVAL_ARGS="--mode live --allow-live \
  --merchant-url http://127.0.0.1:18001 \
  --sim-url http://127.0.0.1:18200 \
  --suite priority \
  --model-label gpt-6-luna \
  --output /tmp/paymatch-live-priority.json"
```

### Chấm lại snapshot offline

```bash
make eval EVAL_ARGS="--mode snapshot \
  --snapshot-file /tmp/paymatch-live-brd6-snapshot.json \
  --suite brd6"
```

## 7. Trạng thái từng ca & Exit status

| Trạng thái ca | Ý nghĩa |
|---|---|
| `passed` | Chạy thành công và đạt toàn bộ điều kiện chấm |
| `failed` | Hệ thống trả kết quả hợp lệ nhưng sai kỳ vọng (sai severity, thiếu reason code, sai số, thiếu trích dẫn, không hỏi lại, lộ nội dung cấm...) |
| `runner_error` | Lỗi hạ tầng/runner (timeout, HTTP 5xx, lỗi kết nối, cassette miss, guard chặn) |
| `not_run` | Không chạy có chủ đích (cấu hình chưa khả dụng theo API, ca non-invoice, ca thiếu cassette/snapshot) |

| Exit code | Ý nghĩa |
|---|---|
| `0` | Mọi ca đã chạy đều `passed` (`executed > 0`, `failed == 0`, `runner_error == 0`) |
| `1` | Có ít nhất 1 ca `failed` (kết quả hệ thống sai) và không có `runner_error` |
| `2` | Có lỗi runner / transport / timeout / demo guard (`runner_error > 0`) |
| `3` | Sai tham số CLI, tên suite/case/config hoặc định dạng snapshot không hợp lệ |
| `4` | Không có ca nào thực chạy (`executed == 0`, ví dụ yêu cầu `--config single_agent` ở chế độ live/replay) |

## 8. Giới hạn hiện tại

- Cấu hình `single_agent` và `single_agent_with_hard_gates` chưa chạy live/replay được do không sửa `services/agent-runtime` và `contracts/` trong phạm vi A1.
- `TRAP_02_CROSS_ALERT_TENANT_B` (MT6) yêu cầu nhân viên MoMo phát hành cảnh báo chéo qua Console API (`/console/*`), nên được đánh dấu `not_run` trong runner merchant-only hiện tại.
- Chế độ `replay` hiện chỉ có cassette cho 6 ca BRD §14; các ca `sim_all`, `qa`, `multiturn` chạy đầy đủ qua chế độ `live` hoặc `snapshot`.
- `GET /m/conversations/{id}` và `GET /m/jobs/{id}` hiện chưa trả tên model của job hỏi đáp; truyền `--model-label` khi chạy live để gắn nhãn model nhất quán trong báo cáo.
- Với `--mode live --repeat N` (`N > 1`): mỗi lượt lặp phải gọi `:reinvestigate` và quan sát một `job_id` mới hoàn tất; nếu hóa đơn ở trạng thái không thể điều tra lại (ví dụ `paid`, `auto_pay_eligible`, hoặc nhận HTTP `409`), lượt lặp được ghi `not_run` (`REPEAT_REINVESTIGATE_UNAVAILABLE`) thay vì lặp lại kết quả cũ.
- Các chỉ tiêu **MT1, MT3, MT5** chỉ báo cáo tín hiệu **proxy** quan sát được trong harness (`severity`, `reason_codes`, kiểm soát `RBAC`/`proposed_actions`, độ trễ) với `verified_end_to_end: false`; harness không quan sát Payment Gate/ledger hay thời gian thao tác người dùng nên không tuyên bố đã xác minh không trả tiền sai hay tiết kiệm thời gian.
