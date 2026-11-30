import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import {
  ConsoleApiError,
  getEvidenceDocument,
  listAccessLog,
  lookupEvidence,
  TICKET_FORMAT,
} from '../api/client'
import type {
  AccessLogEntry,
  AccessLogOutcome,
  EvidenceChain,
  MaskedEvidenceDocument,
} from '../api/types'
import { cn } from '../lib/cn'
import { vnd, when } from '../lib/format'
import { botLabel, reasonLabel, TICKET_PLACEHOLDER, toolLabel } from '../lib/labels'
import { Button, Card, Dialog, Empty, LoadError, PageHead, Pill, Section, Table, Td } from '../lib/ui'
import { useSession } from '../Shell'

type EvidenceKeyKind = 'rail_txn_id' | 'payment_intent_id' | 'invoice_ref'

const KEYS: { id: EvidenceKeyKind; label: string; placeholder: string }[] = [
  { id: 'rail_txn_id', label: 'Mã giao dịch MoMo', placeholder: 'MOMO…' },
  { id: 'payment_intent_id', label: 'Mã lệnh chi', placeholder: 'pi_…' },
  { id: 'invoice_ref', label: 'Hóa đơn', placeholder: 'MST bán:ký hiệu:số' },
]

const SEV = { green: 'text-green', yellow: 'text-amber', red: 'text-red' } as const
const SEV_LABEL = { green: 'Xanh', yellow: 'Vàng', red: 'Đỏ' } as const
const CHANNEL_LABEL: Record<string, string> = {
  bank_transfer: 'Chuyển khoản',
  virtual_card: 'Thẻ ảo 1 lần',
  escrow: 'Cọc tạm giữ',
}
const PI_STATUS_LABEL: Record<string, string> = {
  created: 'Khởi tạo',
  authorized: 'Đã ủy quyền',
  executing: 'Đang thực thi',
  settled: 'Đã chi',
  failed: 'Thất bại',
  expired: 'Đã hủy/hết hạn',
  denied: 'Bị chặn',
}
const ROLE_APPROVER_LABEL: Record<string, string> = {
  owner: 'Chủ chuỗi',
  accountant: 'Kế toán',
  store_manager: 'Quản lý quán',
}
const VERIFY_LABEL: Record<string, string> = {
  confirmed: 'Đã gọi xác minh thành công',
  not_reachable: 'Không liên lạc được',
  denied_by_vendor: 'Nhà cung cấp phủ nhận',
}
const RESOURCE_TYPE_LABEL: Record<string, string> = {
  evidence_chain: 'Chuỗi bằng chứng',
  evidence_document: 'Chứng từ đã che',
}
const OUTCOME_META: Record<AccessLogOutcome, { label: string; cls: string }> = {
  ok: { label: 'Đã xem', cls: 'text-green' },
  refused: { label: 'Bị từ chối', cls: 'text-red' },
  not_found: { label: 'Không tìm thấy', cls: 'text-muted' },
  ambiguous: { label: 'Tham chiếu mơ hồ', cls: 'text-amber' },
  error: { label: 'Lỗi hệ thống', cls: 'text-red' },
}

const sanitizeDisplayText = (value: string | null | undefined): string =>
  Array.from(value ?? '', (ch) => {
    const code = ch.charCodeAt(0)
    return code < 32 || code === 127 ? ' ' : ch
  })
    .join('')
    .trim()

const describeAccessResource = (resourceType: string, resourceId: string): string => {
  if (resourceType === 'evidence_document') return 'Chứng từ đã che (cùng mã ticket)'
  if (resourceId.startsWith('rail_txn_id:')) return 'Tra theo mã giao dịch MoMo'
  if (resourceId.startsWith('payment_intent_id:')) return 'Tra theo mã lệnh chi'
  if (resourceId.startsWith('invoice_ref:')) return 'Tra theo tham chiếu hóa đơn'
  return 'Truy vấn bằng chứng CSKH'
}

const field =
  'mt-1 block h-9 w-full rounded-md border bg-surface px-2.5 font-mono text-[13.5px] outline-none focus:border-ink/40'

export function Evidence() {
  const session = useSession()
  const [ticket, setTicket] = useState('')
  const [kind, setKind] = useState<EvidenceKeyKind>('rail_txn_id')
  const [value, setValue] = useState('')
  const [chain, setChain] = useState<EvidenceChain | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => () => abortRef.current?.abort(), [])

  const trimmedTicket = ticket.trim()
  const trimmedValue = value.trim()
  const ticketOk = TICKET_FORMAT.test(trimmedTicket)

  const runLookup = useCallback(async () => {
    if (!trimmedValue || !trimmedTicket) return
    abortRef.current?.abort()
    const controller = new AbortController()
    abortRef.current = controller
    setLoading(true)
    setError(null)
    try {
      const result = await lookupEvidence(
        session.staff_jwt,
        trimmedTicket,
        { [kind]: trimmedValue },
        controller.signal,
      )
      if (!controller.signal.aborted) {
        setChain(result)
        setLoading(false)
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') return
      if (!controller.signal.aborted) {
        setChain(null)
        setError(err instanceof ConsoleApiError ? err.message : 'Không tra được chuỗi bằng chứng.')
        setLoading(false)
      }
    }
  }, [session.staff_jwt, trimmedTicket, kind, trimmedValue])

  const submit = (e: FormEvent) => {
    e.preventDefault()
    void runLookup()
  }

  const selectedKey = KEYS.find((k) => k.id === kind)!

  return (
    <div>
      <PageHead
        title="Tra bằng chứng"
        sub="Khách khiếu nại một khoản chi: tra theo mã ticket CSKH để xem toàn bộ chuỗi từ giao dịch, hóa đơn, hợp đồng tới người duyệt. Mọi lượt tra (kể cả khi lỗi) đều được ghi nhật ký truy cập."
      />
      <Card className="p-4">
        <form onSubmit={submit} className="grid gap-3 md:grid-cols-[200px_180px_1fr_auto] md:items-end">
          <label className="text-[13px] font-medium">
            Mã ticket CSKH
            <input
              value={ticket}
              onChange={(e) => setTicket(e.target.value)}
              placeholder="CS-20261126-0001"
              className={cn(field, ticket && !ticketOk ? 'border-red' : 'border-line')}
            />
          </label>
          <label className="text-[13px] font-medium">
            Tra theo
            <select
              value={kind}
              onChange={(e) => setKind(e.target.value as EvidenceKeyKind)}
              className={cn(field, 'border-line font-sans')}
            >
              {KEYS.map((k) => (
                <option key={k.id} value={k.id}>
                  {k.label}
                </option>
              ))}
            </select>
          </label>
          <label className="text-[13px] font-medium">
            {selectedKey.label}
            <input
              value={value}
              onChange={(e) => setValue(e.target.value)}
              placeholder={selectedKey.placeholder}
              className={cn(field, 'border-line')}
            />
          </label>
          <Button
            type="submit"
            variant="primary"
            className="h-9"
            disabled={!trimmedValue || !ticketOk || loading}
            title={!ticketOk ? 'Nhập mã ticket hợp lệ dạng CS-YYYYMMDD-NNNN' : undefined}
          >
            {loading ? 'Đang tra…' : 'Tra cứu'}
          </Button>
        </form>
        <p className="mt-2 text-[12.5px] text-muted">
          {ticket && !ticketOk && <span className="text-red">Mã ticket phải có dạng CS-YYYYMMDD-NNNN. </span>}
          Số tài khoản, số điện thoại, CCCD và email luôn được che mặc định.
        </p>
      </Card>

      {error && (
        <div className="mt-4">
          <LoadError message={error} onRetry={() => void runLookup()} />
        </div>
      )}

      {loading ? (
        <Card className="mt-4 px-4 py-6 text-[13.5px] text-muted">Đang tải chuỗi bằng chứng…</Card>
      ) : chain ? (
        <EvidenceChainView chain={chain} />
      ) : !error ? (
        <Card className="mt-4">
          <Empty
            title="Nhập mã ticket và một mã tra cứu"
            hint="Hỗ trợ tra theo mã giao dịch MoMo, mã lệnh chi hoặc tham chiếu hóa đơn (MST bán:ký hiệu:số)."
          />
        </Card>
      ) : null}
    </div>
  )
}

const Row = ({ k, children }: { k: string; children: ReactNode }) => (
  <tr>
    <Td className="w-44 align-top text-muted">{k}</Td>
    <Td>{children}</Td>
  </tr>
)

function EvidenceChainView({ chain }: { chain: EvidenceChain }) {
  const session = useSession()
  const [docModal, setDocModal] = useState(false)
  const [docData, setDocData] = useState<MaskedEvidenceDocument | null>(null)
  const [docLoading, setDocLoading] = useState(false)
  const [docError, setDocError] = useState<string | null>(null)

  const openDocument = async () => {
    setDocModal(true)
    setDocLoading(true)
    setDocError(null)
    try {
      const doc = await getEvidenceDocument(
        session.staff_jwt,
        chain.ticket_id,
        chain.invoice.document_id,
      )
      setDocData(doc)
    } catch (err) {
      setDocData(null)
      setDocError(err instanceof ConsoleApiError ? err.message : 'Không tải được bản chứng từ đã che.')
    } finally {
      setDocLoading(false)
    }
  }

  const pi = chain.payment_intent
  return (
    <Section
      title={`Ticket ${chain.ticket_id} · mã cửa hàng ${chain.tenant_ref} · đã che thông tin cá nhân`}
      right={
        <Button onClick={() => void openDocument()}>Xem chứng từ đã che</Button>
      }
    >
      <Table head={['Bước', 'Chi tiết']}>
        <Row k="Giao dịch">
          {pi ? (
            <>
              <b className="tabular-nums">{vnd(pi.amount_vnd)}</b> ·{' '}
              {CHANNEL_LABEL[pi.channel] ?? 'Chuyển khoản'}
              {pi.payee_account_masked && (
                <>
                  {' '}
                  tới <span className="font-mono">{pi.payee_account_masked}</span>
                </>
              )}{' '}
              · {PI_STATUS_LABEL[pi.status] ?? 'Đã ghi nhận'}
              {(pi.settled_at || pi.transfer_memo) && (
                <span className="block text-[12.5px] text-muted">
                  {pi.settled_at ? `Tất toán lúc ${when(pi.settled_at)}` : ''}
                  {pi.settled_at && pi.transfer_memo ? ' · ' : ''}
                  {pi.transfer_memo ? `Nội dung: ${sanitizeDisplayText(pi.transfer_memo)}` : ''}
                </span>
              )}
            </>
          ) : (
            <span className="text-muted">Chưa có lệnh chi trên cổng thanh toán.</span>
          )}
        </Row>
        <Row k="Hóa đơn gốc">
          <span className="font-medium">{chain.invoice.seller_name || 'Chưa rõ tên người bán'}</span> · MST{' '}
          <span className="font-mono">{chain.invoice.seller_tax_id}</span> · {chain.invoice.symbol} số{' '}
          {chain.invoice.number}
          {chain.invoice.total_vnd !== null && chain.invoice.total_vnd !== undefined && (
            <>
              {' '}
              · <span className="tabular-nums font-medium">{vnd(chain.invoice.total_vnd)}</span>
            </>
          )}
          <span className="block text-[12.5px] text-muted">
            {chain.invoice.payee_account_masked && (
              <>
                TK nhận: <span className="font-mono">{chain.invoice.payee_account_masked}</span> ·{' '}
              </>
            )}
            {chain.invoice.seller_phone_masked && (
              <>
                SĐT: <span className="font-mono">{chain.invoice.seller_phone_masked}</span> ·{' '}
              </>
            )}
            SHA-256 gốc: <span className="font-mono break-all">{chain.invoice.document_sha256.slice(0, 16)}…</span>
          </span>
        </Row>
        <Row k="Hợp đồng đã đối chiếu">
          {chain.contract_items_matched.length ? (
            chain.contract_items_matched.map((c) => (
              <span key={c.item_id} className="block">
                {c.name}{' '}
                <span className="text-muted">
                  · {vnd(Number(c.unit_price))}
                  {c.pack_spec ? ` / ${c.pack_spec}` : ''}
                </span>
              </span>
            ))
          ) : (
            <span className="text-muted">Không có dòng hợp đồng khung khớp.</span>
          )}
        </Row>
        <Row k="Kết luận kiểm tra">
          {chain.findings.length ? (
            chain.findings.map((f) => (
              <span key={f.finding_id} className="mb-1.5 block last:mb-0">
                <span className="font-medium">{botLabel(f.bot_id)}</span>:{' '}
                <span className={cn('font-medium', SEV[f.severity])}>{SEV_LABEL[f.severity]}</span>{' '}
                <span className="text-muted">({f.reason_codes.map(reasonLabel).join(', ')})</span>
              </span>
            ))
          ) : (
            <span className="text-muted">Chưa có kết luận kiểm tra.</span>
          )}
        </Row>
        <Row k="Nguồn đã đối chiếu">
          {chain.tool_calls.length ? (
            <div className="flex flex-wrap gap-2">
              {chain.tool_calls.map((t) => (
                <Pill key={t.tool_call_id} tone={t.provenance === 'untrusted' ? 'amber' : 'muted'}>
                  {botLabel(t.bot_id)} · {toolLabel(t.tool_id)}
                  {t.provenance === 'untrusted' ? ' (nguồn ngoài)' : ''}
                </Pill>
              ))}
            </div>
          ) : (
            <span className="text-muted">Không ghi nhận lượt gọi công cụ.</span>
          )}
        </Row>
        <Row k="Phê duyệt">
          {chain.approval ? (
            <>
              {chain.approval.method === 'mandate'
                ? 'Tự chi theo quy tắc đã ký'
                : `${ROLE_APPROVER_LABEL[chain.approval.approver_role ?? ''] ?? 'Chủ chuỗi'} duyệt lúc ${when(chain.approval.created_at)}`}
              {chain.approval.verification_result && (
                <span className="block text-[12.5px] text-muted">
                  Xác minh gọi lại: {VERIFY_LABEL[chain.approval.verification_result] ?? 'Đã ghi nhận'}
                </span>
              )}
            </>
          ) : (
            <span className="text-muted">Chưa có bản phê duyệt.</span>
          )}
        </Row>
      </Table>

      {docModal && (
        <Dialog title="Tóm tắt hồ sơ hóa đơn hiện tại (đã che PII)" onClose={() => setDocModal(false)} wide>
          {docLoading ? (
            <p className="mt-3 text-[13.5px] text-muted">Đang tải bản tóm tắt hồ sơ đã che…</p>
          ) : docError ? (
            <div className="mt-3">
              <LoadError message={docError} onRetry={() => void openDocument()} />
            </div>
          ) : docData ? (
            <div className="mt-3 space-y-3">
              <div className="rounded-lg border border-line bg-ground/60 p-3 text-[12.5px]">
                <p>
                  <span className="text-muted">Mã ticket:</span>{' '}
                  <span className="font-mono font-medium">{docData.ticket_id}</span> ·{' '}
                  <span className="text-muted">Nhận tệp gốc lúc:</span> {when(docData.received_at)}
                </p>
                <p className="mt-1 break-all">
                  <span className="text-muted">SHA-256 tệp gốc:</span>{' '}
                  <span className="font-mono">{docData.sha256}</span>
                </p>
              </div>
              <pre className="max-h-[360px] overflow-auto rounded-lg border border-line bg-surface p-3 font-mono text-[12px] whitespace-pre-wrap break-all">
                {docData.masked_text}
              </pre>
              <p className="text-[12px] text-muted">
                Đây là bản tóm tắt hồ sơ hóa đơn hiện tại và nguồn dữ liệu đã xác minh (không hiển thị XML/PDF gốc); số tài khoản và số điện thoại đã được che. Quyền xem có hiệu lực trong 1 giờ cho cùng mã ticket.
              </p>
            </div>
          ) : null}
        </Dialog>
      )}
    </Section>
  )
}

export function AccessLog() {
  const session = useSession()
  const [ticketFilter, setTicketFilter] = useState('')
  const [rows, setRows] = useState<AccessLogEntry[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(
    async (signal?: AbortSignal) => {
      setLoading((prev) => (rows === null ? true : prev))
      setError(null)
      try {
        const page = await listAccessLog(
          session.staff_jwt,
          ticketFilter.trim() ? { ticket_id: ticketFilter.trim() } : {},
          signal,
        )
        if (!signal?.aborted) {
          setRows(page.items)
          setLoading(false)
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (!signal?.aborted) {
          setError(err instanceof ConsoleApiError ? err.message : 'Không tải được nhật ký truy cập.')
          setLoading(false)
        }
      }
    },
    [session.staff_jwt, ticketFilter, rows],
  )

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError(null)
    void listAccessLog(
      session.staff_jwt,
      ticketFilter.trim() ? { ticket_id: ticketFilter.trim() } : {},
      controller.signal,
    )
      .then((page) => {
        if (!controller.signal.aborted) {
          setRows(page.items)
          setLoading(false)
        }
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (!controller.signal.aborted) {
          setError(err instanceof ConsoleApiError ? err.message : 'Không tải được nhật ký truy cập.')
          setLoading(false)
        }
      })
    return () => controller.abort()
  }, [session.staff_jwt, ticketFilter])

  return (
    <div>
      <PageHead
        title="Nhật ký truy cập"
        sub="Ai xem bằng chứng nào, theo mã ticket nào, lúc nào. Ghi nhận cả những lượt bị từ chối hoặc sai định dạng."
        right={
          <input
            aria-label="Lọc theo mã ticket"
            value={ticketFilter}
            onChange={(e) => setTicketFilter(e.target.value)}
            placeholder="Lọc mã ticket (CS-…)"
            className="h-8 w-56 rounded-md border border-line bg-surface px-2.5 font-mono text-[13px] outline-none focus:border-ink/40"
          />
        }
      />

      {error && (
        <div className="mb-4">
          <LoadError message={error} onRetry={() => void load()} />
        </div>
      )}

      {loading && rows === null ? (
        <Card className="px-4 py-6 text-[13.5px] text-muted">Đang tải nhật ký truy cập…</Card>
      ) : rows !== null ? (
        rows.length ? (
          <Table head={['Lúc', 'Người xem', 'Ticket', 'Loại tài nguyên', 'Phạm vi tra cứu', 'Kết quả']}>
            {rows.map((x) => {
              const outcome = OUTCOME_META[x.outcome] ?? OUTCOME_META.ok
              const safeTicket = sanitizeDisplayText(x.ticket_id)
              return (
                <tr key={x.log_id}>
                  <Td className="whitespace-nowrap text-muted">{when(x.accessed_at)}</Td>
                  <Td>{sanitizeDisplayText(x.staff_name) || 'Nhân viên'}</Td>
                  <Td className="font-mono text-[12.5px]">
                    {safeTicket && !TICKET_PLACEHOLDER[safeTicket] ? (
                      safeTicket
                    ) : (
                      <span className="font-sans text-red">{TICKET_PLACEHOLDER[safeTicket] ?? 'Thiếu mã ticket'}</span>
                    )}
                  </Td>
                  <Td className="whitespace-nowrap text-muted">
                    {RESOURCE_TYPE_LABEL[x.resource_type] ?? 'Bằng chứng'}
                  </Td>
                  <Td className="text-[13px] text-muted">
                    {describeAccessResource(x.resource_type, sanitizeDisplayText(x.resource_id))}
                  </Td>
                  <Td className={cn('whitespace-nowrap font-medium', outcome.cls)}>{outcome.label}</Td>
                </tr>
              )
            })}
          </Table>
        ) : (
          <Card>
            <Empty title="Chưa có lượt truy cập nào" hint="Mọi lượt tra cứu ở mục Tra bằng chứng sẽ xuất hiện tại đây." />
          </Card>
        )
      ) : null}
    </div>
  )
}
