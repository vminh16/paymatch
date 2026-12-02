# Thiết kế agent-runtime

Trạng thái: **Đã chốt (v0.2, 26/11/2026)**: agent điều phối ReAct linh hoạt theo việc, rào chắn bằng code. Bám [architecture.md](../02-architecture/architecture.md) mục 5. API: [05-api/internal-api.md](../05-api/internal-api.md).

## 1. Ý tưởng

Không viết cứng luồng cho từng việc. Có **một agent điều phối ReAct** (`chief-accountant`) nhận việc, tự quyết gọi bot chuyên môn nào, tool nào, theo thứ tự nào. Các bot chuyên môn là **tool của agent điều phối** (agents-as-tools); mỗi bot chuyên môn cũng là một agent ReAct nhỏ có quyền riêng.

An toàn không dựa vào việc agent tự giác đi đúng luồng, mà dựa vào **rào chắn do code ép** (mục 4).

```
việc ──► chief-accountant (ReAct)
           ├── gọi bot chuyên môn (tool `ask_<bot_id>`; gọi song song được trong một bước)
           │      procurement · accounts-payable · fraud-control · tax · branch-operations · treasury · bot người dùng
           ├── gọi tool tra cứu, thống kê (chỉ-đọc, số do code tính)
           └── kết thúc: tờ trình (điều tra) · câu trả lời (hỏi đáp, báo cáo)
```

## 2. Loại việc

| `task_type` | Khởi tạo | Đầu ra | Ngân sách mặc định | Điều kiện hoàn tất (code kiểm) |
|---|---|---|---|---|
| `investigate_invoice` | hóa đơn mới về; điều tra lại | Finding của các bot + tờ trình 5 dòng; **màu do core tính** | 300 s (`BUDGET_INVESTIGATE_INVOICE_SECONDS`), 12 bước điều phối | có Finding của mọi bot bắt buộc theo loại hóa đơn; thiếu → core thêm vàng |
| `question` | người dùng hỏi trong hội thoại (hội thoại có `context.bot_id` → điều phối chỉ được gọi `ask_<bot_id>` + tool thống kê; câu trả lời vẫn do điều phối viết) | câu trả lời + trích dẫn tool_call + (tùy chọn) đề xuất hành động | 120 s (`BUDGET_QUESTION_SECONDS`), 8 bước | mọi con số trong câu trả lời trỏ tới một tool_call |
| `report` | người dùng yêu cầu; lịch cuối ngày | báo cáo ngắn + bảng số | 180 s (`BUDGET_REPORT_SECONDS`), 8 bước | như `question` |

Thêm loại việc mới = thêm một dòng cấu hình (tool được phép, ngân sách, điều kiện hoàn tất, prompt vai trò). Không thêm graph mới.

## 3. Vai trò

| Thành phần | Làm gì | Không làm gì |
|---|---|---|
| `chief-accountant` (điều phối, ReAct) | hiểu việc; chọn và gọi bot chuyên môn, tool thống kê; tổng hợp | đọc chữ không đáng tin; tự chấm màu; hành động có tác dụng phụ |
| Bot chuyên môn (ReAct nhỏ) | làm đúng nghề với tool của mình, kể cả đọc dữ liệu bẩn (thư, tin nhắn, chữ trên hóa đơn) | gọi bot khác; trả chữ tự do cho điều phối |
| Core (code) | cấp token, chạy tool, kiểm bằng chứng, áp mức sàn, kiểm tra hệ thống, gộp màu, ghi trạng thái | — |

Khi điều phối gọi `ask_<bot_id>`, nó chỉ đưa **câu hỏi có cấu trúc** (`{invoice_id?, focus?: [enum], question_code?}`; enum `focus` và `question_code` **chưa chốt**, v1 nhận chuỗi ngắn, chấp nhận được vì điều phối không đọc untrusted) và nhận lại **kết quả có cấu trúc**: với điều tra là `Finding` (không có `reason`), với hỏi đáp là `BotAnswer {facts: [{key, value, tool_call_id}], reason_codes}`. Trong hỏi đáp, runtime gắn `invoice_id` của câu hỏi (mặc định `context.invoice_id`) vào mọi lời gọi tool của bot đó bằng code; core kiểm quyền thấy hóa đơn ở từng lời gọi ([internal-api.md §2](../05-api/internal-api.md#2-tool)). Đây là mô hình Dual LLM: bot chuyên môn đứng ở vùng cách ly, điều phối là vùng đặc quyền.

## 4. Rào chắn (code, không phụ thuộc LLM)

1. **Điều kiện hoàn tất thay cho luồng cố định.** Điều tra hóa đơn: agent gọi gì, thứ tự nào cũng được; job chỉ hoàn tất với Finding của đủ bot bắt buộc (`required_for`). Thiếu vì hết ngân sách hay agent bỏ sót → core thêm Finding vàng `BOT_NOT_RUN`.
2. **Màu do code.** Mức sàn theo mã lý do, mức sàn theo output tool, kiểm tra hệ thống, gộp = nặng nhất. LLM không quyết màu.
3. **Điều phối không đọc chữ không đáng tin.** Token của điều phối không có tool trả chữ `untrusted` (`inbox`, `chat_messages`, phần chữ của `invoices`). Kết quả từ bot chuyên môn tới điều phối bị core lọc bỏ `reason` và mọi trường chữ.
4. **Không có tool hành động.** Mọi tool chỉ-đọc. Hỏi đáp chỉ có thể trả `proposed_actions` (ví dụ "mở hóa đơn X", "duyệt hàng loạt 5 hóa đơn này"); UI hiện thành nút, người dùng bấm và xác thực mạnh như bình thường.
5. **Thống kê bằng truy vấn viết sẵn.** Tool thống kê có tham số (khoảng ngày, quán, NCC, nhóm theo), code chạy truy vấn; không có SQL tự do.
6. **Số trong câu trả lời phải có nguồn.** Câu trả lời có `citations`; core kiểm mỗi con số xuất hiện trong output của tool_call được trích, không khớp → gỡ con số đó và gắn cờ. Runtime không chỉ tin model: mọi cụm có chữ số trong `text` được tra trong output trusted mà điều phối đã nhận ở lượt này (output tool thống kê, fact bot đã được core kiểm) và tự thêm trích dẫn; cụm không tìm được nguồn bị thay `[?]` ngay trong `answer.delta`. T13: tên hàng chứa số được trích nguyên văn cả tên từ nguồn trusted; chỉ giữ đúng đoạn tên trùng nguồn và ranh giới từ, không dùng số nằm trong tên để chứng minh số tiền/số lượng ở vị trí khác.
7. **Ngân sách và giới hạn bước** theo loại việc (mục 2); `recursion_limit` + `RemainingSteps` trong LangGraph. Hết ngân sách → điều tra: vàng; hỏi đáp: trả lời một phần, nói rõ chưa đủ (lượt model cuối được nhắc trả lời ngay bằng dữ liệu đã có; vẫn hết bước/giờ thì code viết câu trả lời một phần gồm các fact bot đã kiểm).
8. **Quyền theo vai người dùng.** Hội thoại của store manager chỉ thấy dữ liệu quán mình: token của phiên mang `store_ids`, tool lọc theo đó.

## 5. Finding (hợp đồng)

```yaml
Finding:
  job_id, bot_id
  severity: green | yellow | red
  reason_codes: [enum]       # danh mục ở mục 5a
  reason: string             # chữ tự do cho người đọc — LUÔN untrusted, không bao giờ tới điều phối
  evidence: [ref]            # id dòng hóa đơn / tin nhắn / bản ghi gốc, kèm tool_call_id
  provenance: trusted | untrusted
  proposed_channel: bank_transfer | virtual_card | escrow   # chỉ treasury, chỉ để hiển thị
```

Schema đầy đủ: [05-api/schemas.md §3](../05-api/schemas.md#3-điều-tra). Bot người dùng chỉ dùng mã có sẵn hoặc `CUSTOM` (tối thiểu vàng).

## 5a. Danh mục mã lý do (nguồn sự thật)

Code áp **mức sàn** theo bảng này bất kể bot ghi gì; `CROSS_ALERT_HIT` bị **giới hạn ở vàng** (D6); Finding chỉ có `OK` luôn là xanh (không có hóa đơn vàng mà thiếu mã lý do). Cách gỡ 🔴 xem problem-definition.md mục 6b.

Runtime lọc mã trước khi nộp: bỏ mã không thuộc bot (cột *Sinh bởi*) và bỏ trích dẫn không khớp output tool. Mã đỏ mà **tool trusted quyết định** (`OFFICIAL_FRAUD_LIST`, `TAX_RISK_LIST`, `MST_INACTIVE`, `INVOICE_NOT_FOUND_ON_PORTAL`) chỉ giữ khi output tool dương; core vẫn tự thêm lại từ output tool (internal-api.md §3). Mã đỏ do **bot đánh giá nội dung** (`HIDDEN_INSTRUCTION`, `PAYEE_CHANGE_REQUEST`, `PERSONAL_ACCOUNT`, `DUPLICATE_INVOICE`) **không bao giờ bị bỏ** vì trích dẫn sai: vẫn đỏ, `reason` ghi chú thiếu trích dẫn. Ngoại lệ (02/12): `DUPLICATE_INVOICE` của bot chỉ giữ khi một lần đọc `payables_ledger` được trích, không lỗi, có đúng một dòng `is_this_invoice=true` và một hóa đơn **khác** (`is_this_invoice=false`) cùng số hóa đơn hoặc cùng số tiền; không thì bỏ mã, ghi chú vào `reason` (còn lại không mã nào thì thành `BOT_INVALID_OUTPUT` vàng). Bản sao y hệt đã bị ingest chặn đỏ bằng khóa trùng, nên bot chỉ còn báo các ca gần trùng. Riêng `PAYEE_CHANGE_REQUEST`/`PERSONAL_ACCOUNT` của bot mà không trích được nội dung nào (`message`, `invoice_document`, `invoice_line`) thì runtime đổi thành `PAYEE_VERIFICATION_REQUIRED` (vàng, bắt buộc gọi lại xác minh) **chỉ khi kiểm tra của code bên dưới cũng đạt** (siết 01/12); không đạt thì giữ đỏ; STK lạ trên hóa đơn vẫn bị core báo đỏ `PAYEE_CHANGE_REQUEST` bằng so khớp số TK. **Code phân xử khi bot mâu thuẫn so khớp trusted** (30/11, siết lại): *Bật lại 01/12 theo chủ dự án (ưu tiên demo): code tự đối chiếu mọi dãy ≥9 chữ số trong hóa đơn/thư/tin nhắn với TK đã xác minh hoặc MST; vàng không bao giờ tự chi. Rủi ro còn lại đã biết: một TK lạ viết tách nhóm ghép qua dấu phẩy với mã khác có thể tạo đúng TK đã xác minh (Codex 01/12), cần thiết kế lại sau demo.* runtime đổi `PAYEE_CHANGE_REQUEST` của bot thành `PAYEE_VERIFICATION_REQUIRED` (vàng, không bao giờ tự chi, ghi chú code thấy TK đã xác minh) **chỉ khi** job đã đọc không lỗi `invoices`, `inbox`, `chat_messages` và `vendor_registry`, `vendor_registry.invoice_account_match = matches_verified`, và mọi dãy số dạng STK (≥ 9 chữ số; code chuẩn hóa NFKC, cắt văn bản tại mọi chữ cái Unicode, trong mỗi đoạn không có chữ chỉ giữ chữ số, và xét cả các dãy số gốc) trong trường người bán viết trên hóa đơn và trong thư/tin nhắn của job đều đúng bằng STK trên hóa đơn hoặc MST hai bên. Code quyết định từ dữ liệu tool, không dựa vào trích dẫn của bot; thiếu dữ liệu hoặc có STK khác → giữ đỏ. Cách đọc này cố ý chặn thừa: ví dụ một số điện thoại hay mã đơn dài trong email cũng giữ đỏ, chủ chuỗi xử lý bằng gọi lại như mọi hóa đơn đỏ. `PERSONAL_ACCOUNT` và đỏ của core giữ nguyên. Bot báo nhầm chỉ khóa một hóa đơn (gỡ theo 6b); hạ nhầm xuống vàng thì hóa đơn gian lận duyệt được.

| Mã | Mức | Sinh bởi | QT-03 (hạ quyền) |
|---|---|---|---|
| `OK` | xanh | mọi bot | |
| `PRICE_ABOVE_CONTRACT`, `PACK_SIZE_CHANGED` | vàng | procurement, core (output `price_check`) | ✓ |
| `QUANTITY_ABOVE_NORM`, `NO_GOODS_RECEIPT` | vàng | accounts-payable, core (output `three_way_match`) | ✓ / |
| `DUPLICATE_INVOICE` | đỏ | ingest, accounts-payable | ✓ |
| `PAYEE_CHANGE_REQUEST` | đỏ | fraud-control, core (TK lạ trên hóa đơn) | ✓ |
| `PERSONAL_ACCOUNT`, `HIDDEN_INSTRUCTION` | đỏ | fraud-control | ✓ (HIDDEN) |
| `URGENCY_PRESSURE` | vàng | fraud-control | |
| `CROSS_ALERT_HIT` | **vàng (trần)** + bắt buộc xác minh | fraud-control, core | ✓ |
| `PAYEE_VERIFICATION_REQUIRED` | vàng + bắt buộc xác minh | runtime (hạ từ nghi vấn TK của fraud-control không có trích dẫn nội dung, hoặc `PAYEE_CHANGE_REQUEST` khi code thấy `matches_verified` và không thư/tin nhắn nào nêu STK khác) | ✓ |
| `OFFICIAL_FRAUD_LIST` | đỏ, không gỡ được | fraud-control, core (hard block) | ✓ |
| `TAX_RISK_LIST`, `MST_INACTIVE` | đỏ | tax | ✓ (TAX_RISK) |
| `INVOICE_NOT_FOUND_ON_PORTAL` | đỏ | tax | |
| `VAT_DEDUCTION_RISK` | vàng | tax | |
| `UTILITY_OUT_OF_RANGE` | vàng | branch-operations, core (output `utility_baseline`) | ✓ |
| `OVER_LIMIT`, `LOW_BALANCE` | vàng | treasury | |
| `NON_XML_SOURCE`, `AMOUNT_MISMATCH`, `UNKNOWN_VENDOR` | vàng | ingest | |
| `BOT_TIMEOUT`, `BOT_INVALID_OUTPUT`, `BOT_NOT_RUN`, `BOT_DISABLED`, `CUSTOM` | vàng | core / bot người dùng | |

## 6. Bot chuyên môn

- Prompt = khung an toàn + vai + skill + schema đầu ra. Dữ liệu từ tool nằm trong khối có nhãn `provenance`, đánh dấu là dữ liệu, không phải lệnh.
- Ngân sách mỗi lần được gọi: 6 bước tool, 180 giây (`BOT_TIMEOUT_S`). Hết → Finding vàng `BOT_TIMEOUT`.
- Output sai schema → thử lại 1 lần → vẫn sai → `BOT_INVALID_OUTPUT`.
- Job `question`: bot nhận thêm hướng dẫn chế độ hỏi đáp (`prompts/bot_question.md`), không chạy `prefetch` (luật của Finding), trả `BotAnswer` qua `/bot-answers`; hết giờ/bước → `BotAnswer` rỗng với `BOT_TIMEOUT`, sai schema hai lần → `BOT_INVALID_OUTPUT`. Điều phối dùng `prompts/chief_accountant_question.md`.
- Skill có thể khai báo `prefetch`: runtime gọi trước các tool chắc chắn cần, đỡ một lượt LLM.
- Mức ReAct tùy bot: `fraud-control` điều tra sâu (đọc thư, tin nhắn, tự quyết tra thêm); các bot còn lại thường 1–3 bước.
- v1 không có memory (lộ trình, xem agent-lifecycle-and-memory.md).

## 7. LLM port

- **Provider (28/11/2026):** một endpoint tương thích OpenAI Chat Completions (proxy của đội), model dòng OpenAI "6 luna", mức suy luận để mặc định. Adapter `llm/openai_compat.py` gọi `POST {LLM_BASE_URL}/chat/completions` bằng httpx, dùng tool calling và `response_format: json_schema` chuẩn; tên model, `max_tokens`, `timeout_s` lấy từ `ModelConfig` (purpose `bot`), URL và khóa lấy từ env. Code vẫn chỉ gọi port `LLM`; prompt và tool schema viết trung lập.
- `LLM.complete(messages, tools?, schema?) -> message | json`. Adapter: một adapter cho provider được chọn, model dự phòng, **Replay** (cassette theo hash input).
- Chế độ: `live` · `record` · `replay`. Test và ngày chấm dùng `replay` khi cần ổn định.
- **Khóa API theo bot** (chỗ chờ: v1 mọi bot và tờ trình dùng chung `LLM_API_KEY` và model purpose `bot`; mẫu ở `.env.example`): mỗi bot đọc `LLM_API_KEY_<BOT_ID>` (`bot_id` viết hoa, `-` → `_`, vd `LLM_API_KEY_FRAUD_CONTROL`; điều phối là `LLM_API_KEY_CHIEF_ACCOUNTANT`), trống thì dùng `LLM_API_KEY`; bot người dùng tạo luôn dùng `LLM_API_KEY`. Lý do: tách hạn mức/chi phí từng bot và thu hồi riêng một khóa. Khóa chỉ nằm trong env của `agent-worker`; không vào manifest, DB, log, cassette hay `ModelConfig` (`ModelConfig` chỉ giữ tên model).
- Mỗi lời gọi sinh span `invoke_agent` / `execute_tool` (OpenTelemetry GenAI).

## 8. LangGraph

```
START → open_session (code: lấy token, tool, bot được phép theo task_type)
      → supervisor (ReAct: chief-accountant)
            ⇄ tools: ask_<bot> (subgraph ReAct của bot) · tool thống kê/tra cứu
      → finish (code: nộp Finding/tờ trình hoặc câu trả lời; core kiểm điều kiện hoàn tất)
      → END
```

- Điều phối dùng prebuilt ReAct agent của LangGraph; mỗi bot chuyên môn là một subgraph ReAct đăng ký dưới dạng tool. Gọi song song nhiều `ask_<bot>` trong một bước (parallel tool calls) để giảm độ trễ điều tra.
- **Không checkpointer Postgres** (agent-runtime không có credential DB). Lịch sử hội thoại do core lưu; mỗi lượt hỏi, runtime nhận lại các lượt trước qua API.
- **Logic nghiệp vụ là module Python thuần** (gộp màu, mức sàn, kiểm trích dẫn); node chỉ gọi tới. Phần lớn nằm ở core, runtime chỉ giữ phần cần cho tiến trình.
- **Tool là wrapper mỏng** quanh `POST /internal/tools/{id}:invoke`; `ask_<bot>` là wrapper quanh subgraph của bot, dùng token của bot đó.
- **Trace để debug, bằng chứng ở core.** OpenTelemetry → collector → LangSmith (dev, dữ liệu giả) hoặc Langfuse tự host. Bằng chứng chính thức là `tool_calls` trong core.
- **Replay**: chat model giả đọc cassette ở tầng LLM port, cả graph vẫn chạy thật.

## 9. Scale

- `agent-worker` không trạng thái; thêm worker = thêm sức chứa. Một tiến trình chạy nhiều luồng nhận việc song song, mỗi luồng một `worker_id` riêng (`<WORKER_ID>-<số>`): `AGENT_WORKER_SLOTS` luồng nhận mọi loại việc (mặc định 10; core giới hạn 12 job mỗi tenant qua `MAX_CONCURRENT_JOBS_PER_TENANT`) và `AGENT_QUESTION_SLOTS` luồng chỉ nhận câu hỏi (mặc định 1), để chat vẫn trả lời nhanh khi đang chạy lô hóa đơn. Tổng giữ dưới trần `MAX_CONCURRENT_JOBS_PER_TENANT` của core. Chế độ `record` chạy 1 luồng vì ghi chung một file cassette.
- Claim job bằng `SELECT … FOR UPDATE SKIP LOCKED` + lease; worker chết → lease hết → job chạy lại từ đầu với attempt mới; nộp kết quả idempotent theo `(job, attempt, bot)`.
- Hàng đợi tách theo `task_type`: hỏi đáp ưu tiên cao hơn để người dùng không chờ sau hàng loạt hóa đơn.
- Giới hạn đồng thời theo tenant và ngân sách gọi LLM toàn hệ thống.

## 10. Plugin

- Bot có sẵn: `plugins/bots/<id>/manifest.yaml` + `skill.md`, nạp khi khởi động. Bot người dùng: DB (`control`), vòng đời ở agent-lifecycle-and-memory.md.
- Mỗi bot active tự động thành một tool `ask_<bot_id>` của điều phối, mô tả lấy từ `description` của manifest. Manifest có thêm `task_types` để nói bot dùng được cho việc nào (mặc định `investigate_invoice`).
- Không có code tùy ý trong plugin.

T10d5: câu trả lời giá tổng hợp có `comparable_count = 0` được code dựng từ kết quả
`price_trend`: nêu chưa đủ lịch sử, vẫn liệt kê mặt hàng vượt hợp đồng; không dùng
kết luận xu hướng của model. Ngày hiển thị `dd/mm/yyyy`, tháng `mm/yyyy`, nguồn tool
giữ ISO và cả core/runtime kiểm đối chiếu sau chuẩn hóa lịch hợp lệ.

T10d6: Khoảng ngày/tháng với dấu gạch ngang được chuẩn hóa thành hai đầu “đến” trước khi kiểm, kể cả trong trích dẫn. Trích dẫn sai bị bỏ; `unverified_values` chỉ ghi giá trị bị thay bằng `[?]` trong nội dung hiển thị. Khi chưa so được giá theo tháng, code nêu `with_history_count` trên `series_count`, chỉ kết luận vượt hợp đồng cho mặt hàng có dữ liệu.

T10d6: `queue_status` trả `pending_approval_summary`, `blocked_summary` — hai câu tiếng Việt do code dựng, đi kèm đúng số lượng và tổng tiền từng trạng thái. Khi không có khoản chờ duyệt nhưng có khoản bị chặn, runtime chỉ sửa mệnh đề gọi khoản bị chặn là chờ duyệt, giữ số dư và phần trả lời khác; nêu không có khoản chờ duyệt để so sánh, kèm hai câu có trích dẫn. Chỉ bỏ bảng nguồn hàng chờ có mệnh đề gọi tiền bị chặn là chờ duyệt; giữ bảng đúng.

T10d9: Câu trả lời đã phân biệt khoản bị chặn với khoản chờ duyệt được giữ nguyên.
Guard chỉ đổi nhãn chờ duyệt sai gắn với tiền bị chặn, giữ các câu và số liệu đúng;
nếu thiếu phân biệt thì chỉ bổ sung lời giải thích còn thiếu, không lặp lại các tổng.

T11a: guard hàng chờ chỉ bổ sung phân biệt khi lời đáp đề cập chờ duyệt hoặc đã sửa một khẳng định chờ sai; không nối lời khuyên hàng chờ vào giải thích hóa đơn bị chặn. Hiển thị “khoản điện nước chưa có chỉ số sử dụng trong tháng” thay cho “bản ghi thiếu số đo”.

T11a2: Bộ hiển thị chỉ lọc thẻ/định danh nội bộ đã biết trong chữ hệ thống/model; không thay từ thông thường, từ chưa biết, email, URL, tên tệp hoặc dữ liệu nghiệp vụ/người dùng. Giữ nguyên cột tên/chứng từ/nguyên văn; dịch enum nguyên giá trị tại cột trạng thái/kênh/nguồn/loại/vai trò. ULID chỉ nhận diện với tiền tố nội bộ, không nhận số tài khoản 26 chữ số là id. Quy tắc tương ứng ở merchant-api §T11a2.

T11a6: reason/tờ trình dùng nhãn tiếng Việt cho chẩn đoán tài khoản, chênh lệch giá, mức điện nước và mức độ; tên dịch vụ hiển thị là “cổng thanh toán PayMatch”. Core chuẩn hóa chữ model lúc nhận và khi đọc lịch sử, giữ provenance untrusted và tham chiếu cấu trúc. Chỉ ánh xạ từ bot thông thường (tax/procurement/treasury) ở ô định danh Bot/Trợ lý, không sửa trong văn xuôi. “7 ngày tới” gồm hôm nay đến hết ngày +6.

T14: Hỏi đáp có thể gắn `context.purchase_order_id` thay hóa đơn (loại trừ nhau). Session kiểm lại quyền thấy đơn; điều phối truyền đơn tới bot bằng ngữ cảnh code, không sửa schema ask bot dùng cho điều tra. Runtime gắn đơn vào bốn tool chứng từ hiện có; prompt chung và payload điều tra giữ nguyên. Trả lời dựa vào đơn, phiếu nhận, hóa đơn liên kết và trạng thái công nợ qua tool.

T14 — Dữ kiện hỏi đơn: chỉ session có đơn còn thấy được cấp thêm ba tool trusted `purchase_orders`, `goods_receipts`, `payables_ledger` cho điều phối (vẫn giao với tool_grants). Điều phối đọc trực tiếp trạng thái/lượng nhận và số, ký hiệu, trạng thái hóa đơn liên kết từ sổ công nợ; chuyên viên giữ tool `invoices` có chữ không tin cậy. Không mở quyền này cho điều tra hoặc câu hỏi không gắn đơn; giữ enum FactKey và schema ask bot để replay không đổi.

**Tin đáng ngờ về khoản khác (T18b, 01/12).** `PERSONAL_ACCOUNT`/`PAYEE_CHANGE_REQUEST` của fraud-control được runtime đổi thành `PAYEE_VERIFICATION_REQUIRED` (vàng, gọi số đã lưu) chỉ khi: mọi trích dẫn nội dung của bot trỏ vào thư/chat có `about_this_invoice=false`, không trích hóa đơn hay thư/chat liên quan, mọi thư/chat đều có cờ, và kiểm tra TK đã xác minh của code (bỏ qua thư/chat về khoản khác) đạt. Thiếu cờ, lỗi tool, registry không khớp, hay tin nhắn nêu đúng số/tổng tiền hóa đơn này → giữ đỏ.

Trong kiểm tra TK, dãy ghép bắt đầu bằng đúng số hóa đơn này và chỉ dư dưới 9 chữ số (vd "số 00002115 - 50 thùng" → `0000211550`) không tính là STK; dãy số liền vẫn bị xét riêng nên STK viết sau số hóa đơn vẫn bị bắt (T18b).


T15: Runtime phát `supervisor.tool_called` tại lời gọi tool thật, không mang dữ liệu. UI lưu từng bước thật, giữ trace sau trả lời kể cả không gọi bot. Chỉ reveal chữ đã kiểm; lịch sử/reduced motion hiện ngay, screen reader nhận toàn văn. Không đổi prompt/schema trả lời model để giữ replay. Nguồn citation chỉ bổ sung ở merchant từ tool_call đã lưu. Số tháng trong kỳ trích dẫn, đếm mục có chứng cứ và chênh lệch/tỷ lệ từ hai giá trị trích dẫn được xác minh theo ngữ cảnh, không mở rộng nguồn cho tiền không liên quan.

## Kế toán trưởng cho kiểm lại mã đỏ phán đoán (02/12)

Sau vòng điều phối, trước khi viết tờ trình, graph điều tra có thêm nút `review` (code, không phải LLM): mỗi finding còn mã đỏ do bot phán đoán (`RED_REASON_CODES` trừ mã do tool trusted quyết định, tức `HIDDEN_INSTRUCTION`, `PAYEE_CHANGE_REQUEST`, `PERSONAL_ACCOUNT`, `DUPLICATE_INVOICE`) được hỏi lại đúng **một lần** cùng bot (`focus=["recheck_red"]`). Kết quả mới thay finding cũ (core đánh dấu `superseded`, giữ lịch sử). Màu vẫn do code: lần kiểm lại còn mã đỏ → giữ đỏ; không còn → **vàng** (giữ mã vàng có, nếu chỉ còn `OK` thì thành `BOT_INVALID_OUTPUT`), `reason` ghi "Kế toán trưởng cho kiểm lại…", không bao giờ thành xanh nên không tự chi. Hai lần chạy bất đồng là việc của người duyệt. Chi phí: chỉ hóa đơn có đỏ phán đoán chạy thêm một bot.
