# Vòng đời agent và memory

Trạng thái: **Đã chốt mức thiết kế (26/11/2026)**.

## 1. Vòng đời bot

```
draft ──► pending_review ──► active ──► disabled ──► archived
              │ (từ chối)          ▲          │
              └──► draft           └──────────┘ (bật lại)
(lộ trình: pending_review ──► shadow ──► active)
```

| Trạng thái | Ý nghĩa |
|---|---|
| `draft` | Đang soạn (v1: form; lộ trình: chat) |
| `pending_review` | Chờ chủ chuỗi duyệt (bot tenant). Lộ trình: quản trị MoMo duyệt template marketplace |
| `shadow` *(lộ trình)* | Chạy và ghi Finding nhưng **không tính vào màu**; đo tỷ lệ báo nhầm (MT4) |
| `active` | Tính vào màu |
| `disabled` | Tạm tắt (tenant tắt, hoặc MoMo kill switch) |
| `archived` | Thay cho xóa; Finding cũ vẫn trỏ được tới version |

- **Không xóa cứng.** "Xóa" = `archived`.
- **Mỗi lần sửa tạo version mới**; job chốt version lúc mở phiên (`/internal/jobs/{id}/session`).
- **Bot bắt buộc**: `required_for: [invoice_type…]`. Tenant không tắt được; chỉ MoMo tắt qua kill switch. v1: `procurement`, `accounts-payable`, `fraud-control`, `tax` bắt buộc với `goods`; `procurement`, `fraud-control`, `tax` bắt buộc với `software` (QT-01: tự chi phải khớp hợp đồng); `branch-operations` bắt buộc với `utility`; `treasury` bắt buộc với mọi loại.
- **Phạm vi**: `system` (6 bot có sẵn), `tenant` (chủ chuỗi tạo qua form). Lộ trình: `marketplace`.
- Bot `system` mới vào `active` sau khi qua eval. *(Lộ trình)* Shadow bắt buộc với bot tenant mới, mặc định 7 ngày hoặc 30 hóa đơn.
- **Validate khi lưu**: tool ⊆ registry ∩ `tool_grants` của tenant; reason codes hợp lệ; triggers hợp lệ.

## 2. Memory *(Phase 2 — E1 lưu trữ & quản trị, E2 nối runtime)*

| Loại | Ví dụ | Lưu ở |
|---|---|---|
| Hội thoại | — | Không có: mỗi job không giữ trạng thái |
| Dữ kiện nghiệp vụ | danh sách quán, giờ mở cửa, hợp đồng | Bảng DB bình thường, **không phải memory** |
| **Memory của bot** | "NCC sữa hay giao thiếu ~5%"; "Quán 3 tháng 6 đông khách vì sự kiện" | `core.bot_memories`, `core.bot_memory_revisions`, `core.memory_proposals` |

`core.bot_memories`: `tenant_id`, `bot_id`, `subject_type` (`vendor | store`), `subject_id`, `content`, `content_hash`, `provenance` (`trusted | untrusted`), `source_kind` (`merchant_note | merchant_proposal | finding_proposal`), `source_finding_id`, `source_proposal_id`, `source_evidence_refs`, `status` (`active | superseded | revoked`), `version`, `supersedes_memory_id`, `superseded_by_memory_id`, `created_by`, `approved_by`, `approved_at`, `updated_by`, `revoked_by`, `revoked_at`, `revoke_reason`, `expires_at`.

**Ghi**
- Bot không ghi trực tiếp (mọi tool chỉ-đọc). Ở E2, bot đề xuất qua `Finding.memory_proposals`; mọi đề xuất bot (kể cả nguồn `trusted`) đều vào `core.memory_proposals` ở trạng thái `pending` để chủ chuỗi duyệt.
- Chủ chuỗi (`owner`) tự lưu ghi chú `active` trực tiếp, sửa (giữ revision), thu hồi mềm, hoặc duyệt/từ chối đề xuất.
- Kế toán (`accountant`) soạn đề xuất `pending` và xem danh sách ghi chú/đề xuất. Quản lý quán (`store_manager`) không vào màn quản trị.

**Đọc**
- Ở E2: qua tool `bot_memory`, chỉ-đọc, giới hạn theo bot + tenant + quán, gắn provenance `untrusted`.
- Memory chỉ được **tăng** mức nghi ngờ hoặc thêm ngữ cảnh; không bao giờ là nguồn của tài khoản, giá, hay lý do hạ màu.

**Quản lý (E1)**
- Màn quản trị theo bot trên `apps/web` (bật theo cờ `MEMORY_ENABLED`, mặc định tắt): xem, tạo ghi chú/đề xuất, sửa có lưu revision, thu hồi mềm, duyệt/từ chối đề xuất; hạn dùng theo config (mặc định 180 ngày cho memory, 30 ngày cho đề xuất chờ).
- Bot `archived` → memory giữ nguyên để tra cứu và thu hồi, không cho tạo mới/duyệt và không còn được đọc bởi job mới.
