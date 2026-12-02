# PayMatch Phase 2 · Agent chuyên môn, memory và Console

**Trạng thái.** Triển khai trên `feat/phase2-agent-runtime-console`, dựa trên `54ad4c4` của `feat/web-merchant-ui`. Thiết kế tổng hợp từ Codex và Antigravity Neon High. Các API đã triển khai lấy tên và kiểu dữ liệu từ OpenAPI/JSON Schema.

## 1. Phạm vi và tiêu chí sản phẩm

1. **Agent làm đúng nghề.** Sáu bot có hướng dẫn nghiệp vụ riêng, công cụ đúng quyền, kỹ năng có phiên bản. Kế toán trưởng điều phối và giải thích bằng dữ kiện có nguồn.
2. **Chat hiểu câu nối tiếp.** “Hóa đơn đó còn thiếu gì?” tra đúng hóa đơn đang nói, kể cả sau khi tải lại. Nếu nhiều đối tượng cùng hợp lý hoặc nguồn cũ mất quyền, trợ lý hỏi lại mà không để lộ đối tượng ngoài quyền.
3. **Memory dài hạn có kiểm soát.** Chủ chuỗi và kế toán có thể giữ ghi chú nghiệp vụ đã xác nhận để dùng ở các lần hỏi hoặc điều tra sau. Điều tra vẫn ra màu từ dữ kiện nghiệp vụ hiện tại và quy tắc của core.
4. **Console vận hành được.** Nhân viên được phép tìm một job và thấy từng lượt chạy, bot, phiên bản prompt, tool được gọi, kết quả hoặc lý do bị từ chối. Quản trị viên xem danh mục và cấp/thu hồi quyền tool theo tenant, kèm lịch sử.

Để nghiệm thu xuyên suốt, điều tra hóa đơn sữa có phiếu nhập thiếu rồi hỏi “Vậy còn thiếu gì?” sau khi tải lại chat. Mở trích dẫn rồi tra job hỏi đáp trên Console để xác định bot và tool đã xử lý. Thu hồi một quyền test khi token còn hạn, gọi lại và kiểm thấy lần từ chối trong trace. Chạy thêm với quản lý cửa hàng và đối tượng thuộc quán khác. Marketplace, quy trình sự cố đầy đủ, chỉnh prompt trực tiếp trên Console và bộ nhớ tìm kiếm ngữ nghĩa để các đợt sau.

### Hiện trạng đã đối chiếu

| Hiện có | Hệ quả thiết kế |
|---|---|
| Core lưu hội thoại riêng theo người dùng, một lượt đang chờ mỗi hội thoại. Session hỏi đáp gửi chữ của người dùng, lượt assistant chỉ gồm id và citations. Hội thoại có thể gắn hóa đơn hoặc đơn nhập hàng. | Dùng đường chat hiện có và bổ sung tham chiếu có kiểu. Đọc lại quyền hiện tại và dùng trích dẫn mới trong mỗi câu trả lời. |
| Manifest plugin và seed đang khai báo khác nhau về bot hỗ trợ hỏi đáp và loại hóa đơn chạy Thuế/Chống gian lận. | Hợp nhất nguồn cấu hình sau khi xác nhận routing. Lấy bộ quyền và hành vi đang chạy làm mốc hồi quy. |
| `open_job_session` và heartbeat hiện cùng dựng session từ dữ liệu đang active. Seed hiện có thể ghi đè nội dung cùng version. Runtime dùng manifest và nội dung skill đã nhận, Finding lưu một `skill_version` và `prompt_hash`. | Tách dữ liệu bất biến theo attempt khỏi quyền hiện hành. Lưu danh sách skill thực nạp, kể cả lượt chỉ có BotAnswer. |
| `control.tool_grants` có duy nhất một dòng cho cặp tenant–tool. `/internal/tools/{tool_id}:invoke` kiểm token, lease và kill switch. Một số lần gọi bị từ chối trước khi executor ghi vào `core.tool_calls`. | Giữ bằng chứng hiện có, thêm log vận hành có kiểu và kiểm grant đang hiệu lực ở đường gọi thật. |
| Console C1–C3 đã có RBAC, idempotency, xử lý case và tra bằng chứng có ticket. Merchant có trace riêng theo hóa đơn. | Mở rộng Console API nội bộ bằng metadata theo job/attempt. Tận dụng RBAC và audit đang có. |
| `make eval` hiện là TODO. Handoff ghi nhận BRD_05 dao động trên Luna. | Tạo baseline trên các ca có đáp án, phân biệt lỗi tất định với dao động model trước khi đổi prompt. |

[handoff §4a](../handoff/README.md#4a-kế-hoạch-sau-khi-nối-xong-eval--prompt--memory--v2), [log 02/12](../handoff/log-01-12-02-12.md), [runtime](../03-agents/agent-runtime.md), [merchant API](../05-api/merchant-api.md), [internal API](../05-api/internal-api.md), [Console API](../05-api/console-api.md).

## 2. System prompt và kỹ năng

### 2.1 Nội dung và ranh giới

Ghép system prompt theo thứ tự **khung an toàn → bối cảnh nghiệp vụ PayMatch → vai → danh mục skill được cấp**. Điều tra và hỏi đáp chọn hướng dẫn và schema đầu ra tương ứng. Định nghĩa tool đi qua function schema. Kết quả tool, hội thoại và memory đi qua kênh dữ liệu có nhãn provenance. Role/skill là nội dung kiểm duyệt, phát hành cùng phiên bản. Phần `business_context.md` và `role.md` có sẵn là đầu vào biên tập cho bản phát hành này.

| Thành phần | Điều phải làm rõ trong vai |
|---|---|
| Kế toán trưởng | Chọn bot theo yêu cầu và quyền, tổng hợp dữ kiện có nguồn, hỏi lại nếu thiếu đối tượng. Nếu hội thoại gắn bot, giữ giới hạn bot đó theo contract hiện hành. |
| Mua hàng | So đơn giá, quy cách, đơn vị và dòng hợp đồng. Dùng lịch sử giá làm tham chiếu khi thiếu hợp đồng. |
| Công nợ | Đối chiếu hóa đơn, đơn nhập và phiếu nhập đúng quán. Xem giao thiếu hoặc tách lần giao theo chứng từ. |
| Chống gian lận | Kiểm tài khoản đã xác minh, thư yêu cầu đổi tài khoản, chỉ báo giả mạo và chỉ dẫn giấu trong chứng từ. |
| Thuế | Đọc kết quả đối chiếu cổng hóa đơn, trạng thái MST, rủi ro thuế theo quy tắc đã duyệt. |
| Thủ quỹ | Đọc hạn mức, số dư và đề xuất lịch/kênh chi phù hợp. Gate giữ quyền quyết và thực thi chi. |
| Vận hành cửa hàng | Đối chiếu điện nước theo cửa hàng, kỳ, lịch sử và dữ liệu hoạt động để giải thích chênh lệch. |

Chuẩn hóa `plugins/bots/<id>/` thành nguồn phát hành cho manifest, role và skill hệ thống. Core seed từ nguồn đó. Kiểm tra bộ tool, prefetch, `task_types`, `triggers` và `required_for` có cùng giá trị từ plugin đến session. Trước khi đổi routing, đối chiếu `default_bots.py` với manifest và giữ hành vi triển khai hiện tại làm baseline.

Các kiểm tra tất định hiện hành như trùng hóa đơn, mức sàn, đối chiếu tài khoản và giới hạn chi vẫn chạy bằng code. Mỗi quy tắc VAT, ý định mua hoặc tự chi mới cần quyết định nghiệp vụ riêng và test trước khi đưa vào prompt hay policy. Để giữ ranh giới với bot đọc dữ liệu bên ngoài, điều phối nhận `FindingForSupervisor` và `BotAnswer` có kiểu, bot chuyên môn chỉ gọi tool của vai mình. Routing theo P3 có thể triển khai sau khi chốt tín hiệu handoff có kiểu, đặc biệt với hội thoại gắn bot.

### 2.2 Phiên bản, kỹ năng nạp theo nhu cầu và contract

- Hệ thống lưu khung an toàn và bối cảnh dùng chung trong Git. Role và skill hệ thống phát hành từ repo và lưu thành phiên bản bất biến trong `control`. Seed bổ sung bản mới. Nếu cùng version mà nội dung khác, bước kiểm phiên bản báo lỗi, yêu cầu tăng version. Giữ bản cũ để tra lại. `BotSessionGrant` bổ sung `role_md` và metadata skill (id, version, mô tả ngắn, khi nào dùng). Core ghim bot version, tập skill, phiên bản gói prompt và cấu hình model theo `(job_id, attempt)` khi mở phiên lần đầu. Mở lại cùng attempt trả cùng nội dung đã ghim. Heartbeat chỉ làm mới token để thi hành quyền còn hiệu lực. Attempt mới chọn bản đang active. Runtime dùng bundle đúng bản đã ghim. Nếu worker không có bundle tương thích, job đi theo luồng lỗi/budget hiện có.
- `load_skill` là tool cục bộ của runtime, trả nội dung đã ghim trong grant, theo đúng `skill_id@version` của bot. Mỗi skill nạp tối đa một lần mỗi lần gọi bot. Lời gọi lặp trả trạng thái đã nạp. Skill ngoài grant bị từ chối. Lời gọi skill dùng ngân sách riêng trong thời hạn của bot, giữ đủ ngân sách cho tool nghiệp vụ. Escape dấu phân cách `<skill>` và `<memory>` trong mọi dữ liệu đưa vào model để phân biệt với nội dung đã duyệt. Prefetch của tool nghiệp vụ lấy từ manifest/phiên bản bot và tiếp tục qua kiểm quyền, bằng chứng và mức sàn hiện có.
- `prompt_hash` giữ định dạng `sha256:<hex>`, băm biểu diễn có version của đúng khung/bối cảnh/vai/chế độ và danh mục/phần hướng dẫn thực gửi lúc khởi tạo. `skills_used` ghi theo thứ tự nạp và gồm `skill_id`, `version`, `content_sha256` cho từng skill được trả. Hash được tính trên nội dung UTF-8 đã chuẩn hóa như khi đưa vào model. Schema tool/output và cấu hình model được truy lại qua phiên bản đã ghim. Hash của hai lượt nạp skill khác nhau có thể giống nhau ở phần prompt khởi tạo. Cách tái tạo lượt chạy dùng cả `prompt_hash` và `skills_used`. Giữ `skill_version` theo nghĩa tương thích, dùng version của skill chính đã ghim và giữ ràng buộc số nguyên ≥ 1. Dùng `skills_used` để xác định phần thực sự đã nạp, kể cả danh sách rỗng. Dữ liệu khách hàng, nội dung trao đổi và kết quả tool đứng ngoài bản ghi prompt.
- Mở rộng schema session, FindingSubmission/Finding và phần metadata của BotAnswer/trace theo contract. Core đối chiếu id/version/hash skill khai đã dùng với grant của đúng attempt, không dùng metadata này để quyết định màu.
- Rollout theo tenant/phiên bản đã cấu hình, dùng bảng đối chiếu baseline. Phiên đang chạy tiếp tục bundle đã ghim. Giữ đường đọc version cũ và adapter replay hiện có. Cassette được ghi lại bằng dữ liệu sim-world và gắn revision cho kịch bản.

[prompt và skill](../03-agents/prompts-and-skills.md), [bản nháp kiến trúc prompt](../03-agents/prompt-architecture-draft.md), [agent-runtime](../03-agents/agent-runtime.md), [OpenAPI internal](../../contracts/openapi/core-internal.yaml).

## 3. Ngữ cảnh chat và memory

### 3.1 Query rewrite có tham chiếu được kiểm

```mermaid
flowchart LR
    U["Câu hỏi mới"] --> C["Core nạp ngữ cảnh và kiểm quyền"]
    C --> R["Phân giải tham chiếu"]
    R -->|Cần làm rõ| Q["Hỏi lại"]
    R -->|Đủ ngữ cảnh| A["Điều phối gọi tool trong scope"]
    A --> E["Core kiểm nguồn và trả lời"]
```

Giữ `POST /m/conversations/{conversation_id}/messages`, SSE và luồng nhận trả lời. Bổ sung trước bước điều phối ở job `question`. Lượt rõ nghĩa đi thẳng. Với tham chiếu đơn nhất đã gắn, code có thể xác định đối tượng ngay. Lượt nối tiếp cần phân giải dùng cửa sổ hội thoại có giới hạn từ config, đối tượng đã gắn và danh sách ứng viên core đã xác minh. Tận dụng lượt điều phối đầu với ứng viên có kiểu trong bản đầu. Chỉ bật một model call rewrite có ngân sách con khi eval cho thấy còn câu tỉnh lược giải sai và việc tách bước cải thiện kết quả. Mọi cách phân giải dùng chung ba kết quả dưới đây.

| Kết quả đề xuất | Hành vi |
|---|---|
| `as_is` | Điều phối dùng nguyên câu mới nhất. |
| `resolved` | Model chọn chỉ mục ứng viên (`invoice` hoặc `purchase_order`). Core ánh xạ ra ID thật rồi ghép câu mới và tham chiếu đã kiểm thành một truy vấn đủ ngữ cảnh. Giữ nguyên ý định và bộ lọc của câu gốc. |
| `needs_clarification` | Trả câu hỏi làm rõ có mẫu xác định. Nếu có nhiều ứng viên, chỉ hiện lựa chọn đã qua kiểm quyền. Giữ hội thoại mở cho lượt tiếp theo. |

**Thứ tự ràng buộc.** Hội thoại gắn chứng từ có phạm vi cố định theo contract hiện tại. Muốn hỏi chứng từ khác thì dùng thao tác gắn/ngữ cảnh hội thoại khác có sẵn. Trong hội thoại chung, tham chiếu rõ ràng của lượt mới được ưu tiên sau khi core xác minh. “Hóa đơn đó” thử dùng đối tượng đã xác minh ở lượt hoàn tất gần nhất. Hai lượt trước có nhiều ứng viên hợp lý hoặc mất tham chiếu thì hỏi lại. Khi model rewrite lỗi, timeout hoặc trả schema sai, câu rõ ràng đi theo đường cũ. Câu thiếu đối tượng hỏi lại. Nếu bật bước rewrite riêng, timeout của nó nằm trong ngân sách job.

**Nguồn tham chiếu.** Core lưu `turn_refs` trên tin nhắn assistant hoàn tất. Nguồn là attachment đã kiểm và các thực thể được dùng trong câu trả lời, xác minh bằng tool có kiểu và trích dẫn của attempt hiện tại. Duy trì thứ tự kết quả có nguồn để phân giải “cái đầu tiên”. Trong bản đầu lưu ID và thứ tự của hóa đơn/đơn nhập hàng, giới hạn ứng viên theo config. Nếu câu mới nêu chứng từ chưa có trong danh sách, dùng tool tra cứu đã cấp để tìm ứng viên rồi kiểm quyền trước khi chọn. Nhà cung cấp, cửa hàng và kỳ báo cáo có thể thêm sau khi có kịch bản eval và phạm vi đọc tương ứng. Cập nhật cùng giao dịch hoàn tất câu trả lời dưới lease, theo thứ tự lượt. Phiên hỏi đáp chỉ nhận id tin nhắn, citation và `turn_refs` đã kiểm, giữ ranh giới với văn xuôi do model tạo. Không đọc văn xuôi assistant, tin nhắn NCC, payload tool cũ hoặc memory dài hạn để tự chọn ID. Hội thoại cũ dùng được với chứng từ gắn hoặc dữ kiện được xác minh lại. Hỏi lại khi không đủ. Lấy user qua hội thoại, đọc lại role và store_ids từ core.users, giao với phạm vi lúc tạo việc. Kiểm lại ở mở phiên, tool đọc theo người hỏi và đường phát SSE/đọc câu trả lời. Nếu quyền đã bị thu hẹp, loại lịch sử và dữ liệu dẫn xuất thuộc phạm vi cũ trước khi tiếp tục. Với SSE đang mở, kiểm phạm vi trước khi phát mỗi lô. Nếu đã thay đổi thì ngừng phát nội dung và yêu cầu tải lại. Chuỗi trước do người dùng gõ chỉ làm ngữ cảnh, không mở rộng dữ liệu được phép đọc.

**Nguồn câu trả lời.** Với hóa đơn, dùng projection tin cậy của `invoice_explain`. Tool này hiện lọc dữ liệu theo quán nhưng handler lấy `invoice_id` riêng trong input, nên phải khóa ID về đúng hóa đơn đã gắn trước khi truy vấn. Projection kiểm job điều tra mới nhất theo quy tắc core và phân biệt lượt đang chạy với kết quả hoàn tất trước đó. Tool chỉ đọc và ghi `tool_call_id` mới của attempt đang trả lời. Với đơn nhập dùng `purchase_orders`, `goods_receipts`, `payables_ledger`. Khi dựng nút mở nguồn, dùng ID có kiểu đã xác minh trong input/output. Kết quả dạng mảng chỉ trỏ vào một chứng từ nếu xác định được đúng dòng có trích dẫn hoặc chỉ có một phần tử hợp lệ qua kiểm quyền. Nếu điều tra còn chạy, nói đúng trạng thái hiện tại. Số liệu phải có trích dẫn mới đã kiểm. ID cũ chỉ giúp tìm đối tượng. Số lượng, loại hành động và tập đối tượng của đề xuất vẫn do code hiện hành xác minh từ yêu cầu gốc mới nhất. Rewrite chỉ giúp hiểu câu hỏi, kể cả khi lịch sử từng nhắc tới duyệt hoặc chi tiền.

**Contract và dữ liệu.** Bổ sung các trường tùy chọn có kiểu cho `QuestionSessionContext` và dữ liệu hoàn tất job hỏi đáp. Danh sách ứng viên có loại, ID đã xác minh và tham chiếu lượt nguồn và được giới hạn bởi số lượt và dung lượng. Dữ liệu hoàn tất chỉ nhận tham chiếu kèm nguồn kiểm được của lượt hiện tại. Lưu tham chiếu có chỉ mục theo tenant, hội thoại và thứ tự tin nhắn. Core lưu tham chiếu theo tin nhắn, chọn cửa sổ theo số lượt và kích thước từ config. Tin nhắn assistant gửi lại cho runtime giữ id, citations và tham chiếu có kiểu. Giữ tương thích job cũ, client chat cũ và giới hạn hội thoại gắn sẵn. Truyền focus đã kiểm vào tool theo chính sách scope hiện hành. ID do model tự sinh không tham gia cấp quyền.

### 3.2 Memory dài hạn

Đợt đầu dùng PostgreSQL core, theo tenant, bot và đúng subject (vendor/store). `bot_memories` lưu nội dung, provenance của nguồn gốc, subject có kiểu, nguồn Finding nếu có, người tạo/duyệt, phiên bản, ngày hết hạn và trạng thái. Dùng TTL từ config (đề xuất mặc định 180 ngày theo tài liệu), lịch sử sửa và thu hồi. Gắn provenance gốc của nguồn và trạng thái duyệt riêng. Core ghi nhận hai trường từ bằng chứng và thao tác xác thực. Ghi chú merchant và nội dung LLM luôn là dữ liệu khi đi vào prompt. Duyệt chỉ xác nhận cho phép sử dụng. Chủ chuỗi có thể lưu ghi chú trực tiếp. Kế toán có thể soạn đề xuất để chủ chuỗi xác nhận. Bot gửi đề xuất kèm Finding và các tham chiếu bằng chứng của đúng job/attempt/bot. Core tạo mục chờ duyệt từ Finding còn hiệu lực khi attempt hoàn tất, khử trùng theo bot, subject và hash nội dung đang chờ hoặc còn hiệu lực. Chủ chuỗi duyệt hoặc từ chối đề xuất, kể cả đề xuất có nguồn `trusted`, vì văn bản do model tạo có thể chịu ảnh hưởng từ các nguồn khác trong cùng phiên. Phê duyệt tạo đúng một memory trong cùng giao dịch. Đề xuất chờ quá hạn được đóng theo TTL cấu hình. Khi sửa ghi chú đang dùng, lưu revision và audit. Thu hồi ghi chú để ngừng sử dụng. Memory hết hạn hoặc bot archived bị loại tại bước đọc.

`bot_memory` là tool chỉ đọc dành cho bot chuyên môn được cấp quyền, gắn provenance `untrusted`. Registry, schema token và kiểm tra lúc gọi đều loại `bot_memory` khỏi điều phối. Core suy subject từ chứng từ/phạm vi đã xác minh và kiểm tenant, bot, quán, TTL, trạng thái mỗi lần đọc. Với subject nhà cung cấp và quyền giới hạn quán, chỉ trả ghi chú có subject cửa hàng thuộc các quán được giao ở bản đầu. Ghi chú chung về nhà cung cấp dành cho chủ chuỗi và kế toán. Giới hạn số bản ghi và độ dài theo config. Câu hỏi có thể dẫn đến ghi chú mà người hỏi có quyền mở. Core chỉ chuyển tiếp tham chiếu đã kiểm sang câu trả lời. Giữ chữ ghi chú trong luồng hiển thị dữ liệu có provenance, và lấy các khẳng định về giá, tài khoản hoặc số tiền từ tool nghiệp vụ. Kiểm ngay trong validator rằng kết quả `bot_memory` không đủ để làm bằng chứng số hay đáp ứng prefetch bắt buộc. Khi mở kết quả điều tra, core tra cùng scope và hiển thị ghi chú có nhãn tham khảo bên cạnh Finding đã chốt. Bot đọc ghi chú qua `bot_memory` ở chế độ hỏi đáp. Đợt đầu giữ gộp màu và dữ kiện cho Gate trước phần tham khảo. Nếu sau này cần memory chủ động nâng mức nghi ngờ, mở rộng qua tín hiệu có kiểu và quy tắc sàn của core sau khi có eval.

**Contract đề xuất.** `FindingSubmission.memory_proposals` là danh sách tùy chọn có giới hạn và bằng chứng có kiểu. `POST /internal/tools/bot_memory:invoke` dùng đường invoke hiện có. Merchant quản lý memory và đề xuất theo bot qua `GET/POST /m/bots/{bot_id}/memories`, `PATCH /m/bots/{bot_id}/memories/{memory_id}`, `POST …/{memory_id}:revoke`, `GET/POST /m/bots/{bot_id}/memory-proposals` và `POST …/{proposal_id}:approve|:reject` (hai operation riêng). Quyền đọc màn quản trị bản đầu dành cho chủ chuỗi/kế toán. Role quản lý xem ghi chú qua luồng hỏi đáp và trang nguồn có lọc quán. Các POST ghi dữ liệu dùng `Idempotency-Key`. Sửa ghi chú và quyết định đề xuất dùng `If-Match` cho trạng thái/version, cùng kiểm nguyên tử trạng thái `pending` lúc duyệt. Chốt xác thực mạnh trong contract. Mọi truy vấn subject và nguồn áp tenant scope, trạng thái và RLS. Chức năng hiển thị memory cần mở ra đúng nguồn mà người hỏi hiện có quyền xem.

[v2 P5](../01-requirements/v2-plan.md#2-đã-chốt), [memory](../03-agents/agent-lifecycle-and-memory.md#2-memory-lộ-trình--không-có-trong-v1), [internal API](../05-api/internal-api.md), [quy ước API](../05-api/README.md#3-quy-ước-chung).

## 4. Console vận hành agent

### 4.1 Nhật ký job, bot và tool

| Nơi phát | Sự kiện có cấu trúc | Nơi lưu |
|---|---|---|
| Core claim/complete/fail | Trạng thái, attempt, thời gian, kết quả bị thay lượt nếu mất lease. Cập nhật cùng giao dịch nghiệp vụ. | Read model vận hành chỉ có metadata, một attempt cho mỗi lần claim. |
| Runtime | Bắt đầu/kết thúc điều phối, bot, rewrite và load skill, cùng model thực dùng, phiên bản, hash, thời lượng, timeout/sai schema. | Endpoint đề xuất `POST /internal/jobs/{job_id}/trace-events`, ServiceKeyAuth, `worker_id` và `attempt`, giới hạn batch, idempotent theo khóa sự kiện, core khóa lease. |
| Core tool gateway | Bắt đầu/kết thúc gọi tool, provenance, loại kết quả, code lỗi chuẩn, thời lượng, `tool_call_id` khi có bản ghi bằng chứng. Ghi cả từ chối quyền/kill switch với token xác minh được và attempt hợp lệ. | Read model vận hành. `core.tool_calls` vẫn là bằng chứng gốc cho lượt executor đã ghi. |

Một attempt có khóa `(tenant_id, job_id, attempt)`. Sự kiện ghi thêm dùng `event_id` làm khóa thử lại và `span_id` để ghép bắt đầu/kết thúc. Chỉ mục theo job/attempt/thời điểm cho dòng thời gian và theo thời gian/kind/status cho danh sách vận hành. Thời điểm log dùng đồng hồ hệ thống, thời lượng dùng bộ đếm đơn điệu. Một lần gọi tool có khóa tương quan riêng, kể cả gọi lặp cùng tên hoặc chạy song song. Cây cha–con cho thấy bot gọi tool nào. Trace trả đủ attempt và trạng thái `running`, hoàn tất, lỗi hoặc thiếu đoạn tương ứng thực tế. Lấy bot version thật từ snapshot của attempt, kể cả với progress hiện đang gán version 1. Với crash/mất lease, đánh dấu attempt được thay hoặc kết thúc sớm theo dữ liệu claim và lease. Span chưa đóng được hiển thị là thiếu kết quả. Khi có bằng chứng do core ghi, metadata của core quyết định tool đã trả thành công, trả lỗi hay bị từ chối. Span runtime giúp định vị bot hoặc lỗi mạng. Job cũ có thể đọc bằng chứng metadata sẵn có và hiện phần dữ liệu không có. Token không xác minh được đưa vào metrics/nhật ký xác thực tổng hợp, không ghép vào một job bằng claim chưa xác thực. Runtime ghi các lần model gọi tool không được quảng bá và lần nạp skill bị từ chối với nguồn `runtime_local`. Core ghi từ chối quyền, kill switch và input sai, kể cả khi executor chưa tạo bằng chứng. Gateway có thể ghi metadata `LEASE_LOST` vào đúng attempt cũ nếu token và lần claim xác thực được. Giữ đường ghi này riêng khỏi quyền ghi bằng chứng và kết quả của worker. Giới hạn số bản ghi và kích thước, chống lặp theo khóa, bổ sung metric nhận log thất bại. Nếu tool ID gửi đến nằm ngoài registry, chỉ ghi loại từ chối theo danh sách mã cho phép. Lỗi ghi log phụ trợ giữ nguyên kết quả công việc. Console báo lỗi khi truy vấn thất bại và hiện phần dữ liệu thiếu khi bản ghi chưa đến. Ghi bằng chứng/cập nhật lease vẫn theo các rào chắn hiện hành.

**API Console.** Mở `GET /console/jobs/{job_id}/trace` theo §6, dùng `trace_id`, `spans` và `tool_calls`. Trả `attempts[]` có attempt, trạng thái và mốc giờ. Mỗi lượt có `spans`, `tool_calls` và mục tool bị từ chối riêng, cùng bot version, prompt hash, skill và mã lỗi đã chuẩn hóa. Phân trang từng dòng thời gian theo attempt cho job có nhiều bản ghi. Thêm `GET /console/jobs` có phân trang/lọc thời gian, loại job, trạng thái, bot và `tenant_ref` ẩn danh. Vai `platform_admin`, `risk_lead` xem và tra theo job ID. Chức năng tra cứu đọc dữ liệu thật. Lúc có dữ liệu một phần, timeline đánh dấu vị trí thiếu. Lúc tải hoặc lỗi, giữ kết quả đang xem và cho thử lại. UI dùng nhãn tiếng Việt, id phục vụ tìm/đối chiếu có thể sao chép trong vùng vận hành. UI tài khoản merchant tiếp tục dùng trace hóa đơn hiện có.

**Quyền dữ liệu.** Console nhận projection có kiểu qua role `console_api`, DB kiểm role nhân viên cho truy vấn nhạy cảm. Nếu dùng `SECURITY DEFINER`, dùng owner hẹp, tên schema đầy đủ, search path cố định và chỉ cấp EXECUTE cho login thích hợp. Danh mục trường gồm id vận hành, tên tool theo registry, loại lỗi từ danh sách cho phép, thời lượng và hash. Authority của job/tool đến từ core, dữ liệu trace từ runtime không dùng cho quyết định rủi ro hay trả tiền. Payload, prompt text, transcript, stack trace, PII và token ở ngoài projection. Staff xem tài liệu qua luồng tra bằng chứng có ticket hiện có. Log lần đọc trace theo staff, đích và kết quả trong nhật ký vận hành có kiểu. Giữ nguyên `risk.access_log` hiện hành dành cho luồng bằng chứng có ticket. Đặt retention cho metadata theo config và dọn theo lô. `GET /console/audit-log` cho PA/RL tra sự kiện quản trị dạng chỉ đọc. Nhật ký audit chỉ ghi thêm qua đường có quyền và có vòng đời lưu giữ riêng. Lưu trữ bằng chứng và audit tiếp tục theo chính sách tương ứng. Dùng telemetry bên ngoài để chẩn đoán môi trường dev với dữ liệu giả khi cần.

### 4.2 Danh mục, cấp và thu hồi tool

- Mở các endpoint §6 của Console API, gồm `GET /console/tools`, `GET /console/tenants`, `GET /console/tool-grants`, `POST /console/tool-grants`, `POST /console/tool-grants/{grant_id}:revoke`. `platform_admin` quản trị grant. `risk_lead` xem được danh mục tenant theo §6 và xem trace. Tool trong registry vẫn có schema cố định và chỉ đọc. Tool cục bộ như `load_skill` xuất hiện trong trace và được ghi rõ nguồn runtime. Quyền của skill lấy từ phiên bản bot.
- Giữ một dòng `control.tool_grants` mỗi tenant+tool. Bổ sung version tăng khi đổi trạng thái và lịch sử chỉ ghi thêm với staff, lý do khi thu hồi, tenant/tool, thời gian và phiên bản trước/sau. Cấp lại dùng đúng dòng cũ, sinh hiệu lực mới. Viết grant, thay đổi bot tenant phụ thuộc, audit và idempotency trong một giao dịch. UI đọc danh sách quyền đang có và lịch sử. Khi công cụ là prefetch bắt buộc của bot hệ thống, trả danh sách vai bị ảnh hưởng và yêu cầu xác nhận trong cùng contract thu hồi. Thông báo rõ các ca liên quan có thể phải chuyển sang kiểm thủ công trong tenant đó. Khi bot tenant dùng tool bị thu hồi, vô hiệu hóa bot theo §6 và ghi `bot.status_changed`. Bản seed cho triển khai thường chỉ thêm grant mặc định còn thiếu và tôn trọng quyền đã thu hồi. Cấp lại không tự kích hoạt bot. Bot hệ thống bị mất công cụ bắt buộc trong tenant đi theo mức sàn đã có của quy trình điều tra.
- Quyền hiệu lực khi gọi là giao của token, scope của bot và job, grant tenant hiện tại, trạng thái bot và kill switch. Session ghim tập grant và phiên bản grant được cấp cho attempt. `/internal/tools`, heartbeat và invoke lọc theo trạng thái hiện tại. Quyền cấp mới chỉ khả dụng ở session/attempt mới. Thu hồi rồi cấp lại không hồi sinh token cũ do phiên bản đã đổi. Runtime thay bản đồ holder sau mỗi heartbeat thành công để bỏ token của holder không còn được cấp. Đường nộp `BotAnswer` kiểm lại trạng thái bot và kill switch dưới lease, dùng cùng nguyên tắc với Finding. Giữ lỗi `403 TOOL_NOT_GRANTED`, `409 LEASE_LOST` và `423 KILL_SWITCH_ACTIVE` đúng ngữ nghĩa hiện tại. Bật kiểm grant ở gateway cho toàn bộ worker trước khi mở quyền ghi trên Console.
- Kiểm grant trước khi chạy handler. Với lời gọi đang chạy, kiểm lease và khóa/chốt lại grant version khi lưu bằng chứng/trả dữ liệu. Giao dịch thu hồi dùng cùng dòng quyền. Nếu thu hồi đã commit trước khi lần gọi chốt kết quả, kết quả bị từ chối và có log metadata. Lượt đã chốt trước thu hồi là lịch sử hợp lệ. Duy trì thứ tự khóa nhất quán với khóa lease và kiểm bằng test tranh chấp thật. Việc ghi log bị từ chối có thể dùng transaction riêng hẹp sau khi đường call kết thúc, gắn vào attempt đã xác thực.

[Console API §5–6](../05-api/console-api.md#5-tra-bằng-chứng-cho-cskh-f6), [mô hình dữ liệu](../02-architecture/data-model.md), [OpenAPI Console](../../contracts/openapi/core-console.yaml).

## 5. Lộ trình và cổng nghiệm thu

| Mốc | Giao gì | Điều kiện qua |
|---|---|---|
| A · Baseline + trace chỉ đọc | Bộ ca có kết quả kỳ vọng, job/attempt/trace từ Core và runtime, phân quyền Console. | Chạy được baseline trên BRD trọng điểm (POS, đổi tài khoản, giao thiếu) và hội thoại có nguồn. Tái hiện thành công, timeout, quyền bị từ chối và worker mất lease. Kiểm job cũ, log thiếu, staff sai vai và response chứa trường ngoài allowlist. |
| B · Prompt | Prompt nghiệp vụ từng vai, danh mục/nạp skill, ghi version/hash, cassette. | FakeLLM/Replay kiểm đúng call cho từng vai, skill lạ bị chặn, hash ổn định, legacy tương thích. So trước/sau cùng model, bộ ca, dữ liệu và chế độ Gate. Báo biến động theo từng ca với lặp nhiều lượt cho ca dao động. |
| C · Query rewrite | Nối câu hỏi theo hóa đơn, đơn nhập hàng, bằng chứng qua reload và quyền từng quán. | E2E có câu tỉnh lược, “cái đầu tiên” trong danh sách, đổi đối tượng, hai ứng viên, tra job chưa xong, mất quyền giữa lượt và một ca dữ liệu dẫn dụ sinh đề xuất ngoài ý định. |
| D · Quyền tool | Danh mục, cấp/thu hồi, audit và kiểm trực tiếp ở gateway. | Test đồng thời cấp/thu hồi, thử lại cùng idempotency key, token cũ còn hạn, revoke–regrant, tool đang chạy, kill switch đang bật và bot mất prefetch bắt buộc. |
| E · Memory dài hạn | Ghi chú trực tiếp, duyệt đề xuất, read tool và bằng chứng tham khảo. | FakeLLM, Postgres và UI kiểm bot/tenant/quán khác, duyệt hai lần, hết hạn, thu hồi, source lỗi, prompt injection từ note, cùng dữ liệu mà kết quả Gate/màu giữ nguyên. Hai lần điều tra cho thấy ghi chú đã duyệt xuất hiện ở đúng đối tượng. |

Cờ rollout cho trace, phiên bản prompt, rewrite và memory từ env/seed hoặc cấu hình tenant, giữ tắt theo mặc định khi nâng DB. Kiểm tương thích mở rộng contract trước rollout. Cơ chế thu hồi quyền dùng một chính sách nhất quán trên mọi worker trước khi bật thao tác ghi grant trong Console.

Stack demo dùng `TRACE_EVENTS_ENABLED` trên runtime, `PROFESSIONAL_PROMPT_ENABLED` trên internal-api, `QUESTION_CONTEXT_ENABLED` trên merchant-api, `MEMORY_ENABLED` cho quản lý ghi chú và `MEMORY_AGENT_ENABLED` trên cả hai API. Trong Console, PA chọn tenant và cấp tool `bot_memory` trước khi thử câu hỏi có gắn chứng từ. Đồng bộ migration và restart internal-api trước khi dùng trang Quyền công cụ.

Đo baseline tối thiểu trên 6 ca BRD, các ca quyền thanh toán trong luồng demo và bộ hỏi đáp có đáp án. Mở rộng theo handoff lên 36 ca điều tra và khoảng 20 câu hỏi số. Bộ đa lượt có ít nhất 10 kịch bản ghi rõ đối tượng đúng hoặc kỳ vọng hỏi lại. Đề xuất đạt ít nhất 90% ca phân giải sau lần chạy ổn định, với 0 lần đọc sai tenant/quán, 0 hành động ghi tự động và mọi số liệu công bố có nguồn hợp lệ. Báo kết quả theo ca, phiên bản prompt, skill thực nạp và thời gian chạy. Lặp BRD_05 cùng dữ liệu và model để đo tỷ lệ dao động trước và sau thay đổi.

Cổng chung gồm `make contracts`, `make test`, test Postgres và e2e Playwright. Cập nhật reset demo có guard và seeder cho dữ liệu Phase 2 thay đổi theo kịch bản để các lượt e2e độc lập. Kiểm quyền riêng của đường reset và nhật ký production. Eval live dùng dữ liệu sim-world, báo riêng chất lượng vai, tỷ lệ trích dẫn đúng, khả năng phân giải đúng hoặc hỏi lại và độ trễ. Cổng an toàn yêu cầu mọi ca tiền/rủi ro đã định vượt qua, xử lý đúng quyền và lease, bảo toàn nguồn, thử lại idempotent và giữ các bất biến trong repo. Chạy thử app thật với agent thật cho luồng có UI/prompt theo handoff trước khi đưa vào demo. Báo chất lượng theo MT1–MT6 của BRD, kèm mỗi ca mất hoặc sai bằng chứng. [BRD §4](../01-requirements/PayMatch_BRD_v1.0.md#4-mục-tiêu-và-chỉ-số-thành-công)

### Điều phối triển khai và review

A1, A2 và B1 bắt đầu với Antigravity Neon High trong worktree riêng. Sau khi worker A2 dừng, Codex tiếp quản phần đang làm và tự triển khai các hạng mục tiếp theo. Mỗi hạng mục được review diff, kiểm contract và tích hợp trước hạng mục kế tiếp. Thứ tự còn lại là B2a → B2 → C → D → E1 → E2. B1 đã qua review ở mức nội dung chưa kích hoạt. Áp dụng các cổng test và kiểm app thật trong handoff cho từng hạng mục phù hợp.

| Hạng mục | Điều kiện bắt đầu | File hoặc phạm vi chính |
|---|---|---|
| A1 · Baseline eval | Đã review bộ chấm và replay 6 ca BRD. Baseline live chờ stack demo riêng | `eval/` và target `make eval`. Ghi kết quả theo ca/model, có đường kiểm bằng dữ liệu giả và đường chạy live có chủ ý. |
| A2 · Trace Console chỉ đọc | Đã qua test Python, Console và smoke Chrome với hai vai trên stack riêng | Contract Console/internal, projection chỉ đọc của Core, nhật ký thực chạy và bị từ chối, UI trace, test. |
| B1 · Nội dung prompt/skill | Đã qua review nội dung | Role và skill của sáu bot, bối cảnh điều phối, bộ ca review nội dung. Đóng gói assets chưa active để giữ baseline. |
| B2a · Ghép prompt và nạp skill cục bộ | Sau A2 và khi B1 đã qua review | Module ghép prompt, định danh/hash, nạp skill từ bản đã cấp và test FakeLLM/logic. Chờ B2 gắn vào session. |
| B2 · Runtime prompt có phiên bản | A1, A2 và B2a qua review | Nối module B2a với session snapshot, đồng bộ nguồn seed và theo dõi version. Mở sau baseline. |
| C · Ngữ cảnh hỏi đáp | B2 qua review tiếp xúc session và graph | Tham chiếu theo lượt, kiểm quyền, query rewrite và trích dẫn. |
| D · Quyền tool | Sau C. A2 và B2 đã qua review | Grant/revoke, gateway, heartbeat, audit và UI. |
| E1 · Lưu trữ và duyệt memory | Sau D | API merchant chuyên biệt, RLS, TTL và lịch sử. Giữ migration 025 để tích hợp theo thứ tự. Bản đầu để cờ memory tắt. |
| E2 · Memory trong agent | C, D và E1 qua review | Đề xuất từ attempt hoàn tất và tool chỉ đọc theo bot/tenant/quán. |

Ghi thay đổi API vào docs và `contracts/` trước, chạy `make contracts`, có test mới theo AGENTS.md. Ghi kết quả test và điểm chưa xác minh cho từng hạng mục. Mỗi diff qua review trước khi có thay đổi phụ thuộc. Đăng ký riêng số migration, ghép OpenAPI trước rồi tái sinh models khi kết hợp hai nhánh. Chạy cổng nặng tuần tự trên máy dùng chung. Trước khi commit thay đổi UI/prompt, kiểm luồng trên app thật với tài khoản/vai phù hợp. Ghi nhận lựa chọn nghiệp vụ mới vào bảng quyết định trước khi đổi hành vi.

### Quyết định cần chủ dự án chốt

| Điểm cần chốt | Mặc định đề xuất |
|---|---|
| Bản phát hành đầu | A–D cho truy vết, chuyên môn, chat và quyền tool. Tiếp theo E cho memory dài hạn đã duyệt. |
| Duyệt memory | Chủ chuỗi duyệt cả đề xuất bot và ghi chú do kế toán soạn. Chủ chuỗi được thêm ghi chú thủ công. Chốt xác thực mạnh và quyền sửa/thu hồi trước khi ghi contract. |
| Dữ liệu vận hành | PA/RL xem metadata, PA cấp quyền tool, RBAC giữ theo §6. Dùng `tenant_ref` trong trace. Chốt nhãn định danh trên danh mục cấp quyền của PA, retention và ngưỡng vận hành trước rollout. |
| Routing bot | Giữ hành vi seed hiện tại cho MVP. Chốt riêng việc mở Thuế/Chống gian lận cho điện nước và quyền hỏi bot trực tiếp của quản lý quán trước khi thay routing. |
| Luật nghiệp vụ | Chốt riêng mọi quy tắc mới về VAT, ý định mua, tự chi và xử lý khác biệt F12. Dùng hành vi hiện tại làm baseline và giữ tiêu chí cứng cho các ca tiền/rủi ro. |

[repo và test §3–4](../02-architecture/repo-and-testing.md#3-chiến-lược-test), [kiến trúc và bảng quyết định](../02-architecture/architecture.md), [handoff](../handoff/README.md).
