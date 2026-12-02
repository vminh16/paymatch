import { useEffect, useRef, useState, type FormEvent } from 'react'
import { grantTool, listToolAudit, listToolCatalog, listToolGrants, listToolTenants, newIdempotencyKey, revokeTool } from '../api/client'
import type { ConsoleTool, ConsoleToolAudit, ConsoleToolGrant, ConsoleToolTenant, Page } from '../api/types'
import { whenFull } from '../lib/format'
import { botLabel, TOOL_LABEL } from '../lib/labels'
import { Button, Card, PageHead, Table, Td } from '../lib/ui'
import { useSession } from '../Shell'

const fieldClass = 'mt-1 block w-full rounded-md border border-line bg-surface px-3 py-2 text-sm'
const toolLabel = (id: string) => TOOL_LABEL[id] ?? id
const actionLabels: Record<ConsoleToolAudit['action'], string> = {
  'tool_grant.created': 'Cấp quyền',
  'tool_grant.revoked': 'Thu hồi quyền',
  'bot.status_changed': 'Tắt bot',
}

export function ToolGrants(_props: { id?: string }) {
  const { staff_jwt: token, staff } = useSession()
  const canManage = staff.roles.includes('platform_admin')
  const [tenants, setTenants] = useState<ConsoleToolTenant[]>([])
  const [catalog, setCatalog] = useState<ConsoleTool[]>([])
  const [tenantId, setTenantId] = useState('')
  const [toolId, setToolId] = useState('')
  const [grants, setGrants] = useState<ConsoleToolGrant[]>([])
  const [audit, setAudit] = useState<Page<ConsoleToolAudit> | null>(null)
  const [pageCursor, setPageCursor] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  const [selection, setSelection] = useState<ConsoleToolGrant | null>(null)
  const [reason, setReason] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [loading, setLoading] = useState(true)
  const [writing, setWriting] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const operation = useRef<{ signature: string; key: string } | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    void Promise.all([
      listToolTenants(token, controller.signal),
      canManage ? listToolCatalog(token, controller.signal) : Promise.resolve([]),
    ]).then(([page, tools]) => {
      if (controller.signal.aborted) return
      setTenants(page.items)
      setTenantId((previous) => previous || page.items[0]?.tenant_id || '')
      setCatalog(tools)
      if (!page.items.length) setLoading(false)
    }).catch((err: Error) => {
      if (controller.signal.aborted) return
      setLoading(false)
      setError(err.message)
    })
    return () => controller.abort()
  }, [token, canManage, reload])

  useEffect(() => {
    if (!tenantId) return
    const controller = new AbortController()
    setLoading(true)
    void Promise.all([
      canManage ? listToolGrants(token, tenantId, controller.signal) : null,
      listToolAudit(token, tenantId, pageCursor, controller.signal),
    ]).then(([page, history]) => {
      if (controller.signal.aborted) return
      setGrants(page?.items ?? [])
      setAudit(history)
    }).catch((err: Error) => {
      if (!controller.signal.aborted) setError(err.message)
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [token, canManage, tenantId, pageCursor, reload])

  function closeRevoke() {
    setSelection(null)
    setReason('')
    setConfirm(false)
  }

  async function save(event: FormEvent, revoked?: ConsoleToolGrant) {
    event.preventDefault()
    const signature = JSON.stringify([tenantId, toolId, revoked?.grant_id, reason.trim(), confirm])
    const key = operation.current?.signature === signature ? operation.current.key : newIdempotencyKey()
    operation.current = { signature, key }
    setWriting(true)
    setError('')
    setNotice('')
    try {
      const updated = revoked
        ? await revokeTool(token, revoked.grant_id, reason.trim(), confirm, key)
        : await grantTool(token, tenantId, toolId, key)
      operation.current = null
      setNotice(updated.status === 'revoked' ? 'Đã thu hồi quyền công cụ.' : 'Đã cấp quyền công cụ.')
      closeRevoke()
      setToolId('')
      setPageCursor(null)
      setReload((value) => value + 1)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Thao tác chưa hoàn tất.')
    } finally {
      setWriting(false)
    }
  }

  const activeTools = new Set(grants.filter((grant) => grant.status === 'active').map((grant) => grant.tool_id))
  return (
    <div className="space-y-5">
      <PageHead title="Quyền công cụ" />
      <Card className="p-4">
        <label className="block max-w-md text-sm font-medium">
          Chuỗi cửa hàng
          <select className={fieldClass} value={tenantId} disabled={writing} onChange={(event) => {
            setTenantId(event.target.value)
            setPageCursor(null)
            setToolId('')
            setError('')
            setNotice('')
            setGrants([])
            setAudit(null)
            closeRevoke()
          }}>
            {tenants.map((tenant) => <option key={tenant.tenant_id} value={tenant.tenant_id}>{tenant.name}</option>)}
          </select>
        </label>
      </Card>
      {error && <div role="alert" className="flex items-center gap-3 text-sm text-red">
        <span>{error}</span>
        <Button onClick={() => { setError(''); setReload((value) => value + 1) }}>Tải lại</Button>
      </div>}
      {notice && <p role="status" className="text-sm text-green">{notice}</p>}
      {loading && <p role="status" className="text-sm text-muted">Đang tải quyền công cụ…</p>}
      {canManage && tenantId && (
        <Card className="space-y-4 p-4">
          <form className="flex flex-wrap items-end gap-3" onSubmit={(event) => void save(event)}>
            <label className="min-w-48 flex-1 text-sm font-medium">
              Công cụ để cấp quyền
              <select className={fieldClass} value={toolId} disabled={loading || writing} onChange={(event) => setToolId(event.target.value)}>
                <option value="">Chọn công cụ</option>
                {catalog.filter((tool) => !activeTools.has(tool.tool_id)).map((tool) => (
                  <option key={tool.tool_id} value={tool.tool_id}>{toolLabel(tool.tool_id)}</option>
                ))}
              </select>
            </label>
            <Button type="submit" variant="primary" disabled={!toolId || writing || loading}>Cấp quyền</Button>
          </form>
          {toolId && <p className="text-sm text-muted">{catalog.find((tool) => tool.tool_id === toolId)?.description}</p>}
          {grants.length > 0 && <Table head={['Công cụ', 'Trạng thái', 'Phiên bản', 'Thao tác']}>
            {grants.map((grant) => (
              <tr key={grant.grant_id}>
                <Td>{toolLabel(grant.tool_id)}</Td>
                <Td>{grant.status === 'active' ? 'Đang cấp' : 'Đã thu hồi'}</Td>
                <Td>{grant.version}</Td>
                <Td>{grant.status === 'active' && <Button disabled={writing} onClick={() => {
                  closeRevoke()
                  setSelection(grant)
                }}>Thu hồi</Button>}</Td>
              </tr>
            ))}
          </Table>}
          {selection && <form className="space-y-3 rounded-md border border-line p-4" onSubmit={(event) => void save(event, selection)}>
            <h2 className="font-semibold">Thu hồi {toolLabel(selection.tool_id)}</h2>
            <label className="block text-sm font-medium">
              Lý do thu hồi
              <textarea className={fieldClass} maxLength={512} required value={reason} onChange={(event) => setReason(event.target.value)} disabled={writing} />
            </label>
            {selection.required_bot_ids.length > 0 && <label className="flex items-start gap-2 text-sm">
              <input className="mt-1" type="checkbox" checked={confirm} onChange={(event) => setConfirm(event.target.checked)} disabled={writing} />
              <span>Các bot {selection.required_bot_ids.map(botLabel).join(', ')} có thể chuyển hóa đơn sang kiểm tra thủ công. Tôi xác nhận thu hồi quyền.</span>
            </label>}
            <div className="flex gap-2">
              <Button type="submit" variant="danger" disabled={writing || !reason.trim() || (selection.required_bot_ids.length > 0 && !confirm)}>
                Xác nhận thu hồi
              </Button>
              <Button type="button" onClick={closeRevoke} disabled={writing}>Hủy</Button>
            </div>
          </form>}
        </Card>
      )}
      {audit && <Card className="space-y-3 p-4">
        <h2 className="font-semibold">Lịch sử thay đổi</h2>
        {audit.items.length === 0 ? <p className="text-sm text-muted">Chưa có thay đổi quyền công cụ.</p> : (
          <Table head={['Thời gian', 'Hoạt động', 'Người thực hiện', 'Lý do']}>
            {audit.items.map((item) => <tr key={`${item.grant_id}:${item.version}:${item.action}:${item.bot_id ?? ''}`}>
              <Td>{whenFull(item.created_at)}</Td>
              <Td>{actionLabels[item.action]} · {item.bot_id ? botLabel(item.bot_id) : toolLabel(item.tool_id)} · v{item.version}</Td>
              <Td>{item.staff_id}</Td>
              <Td>{item.reason || '—'}</Td>
            </tr>)}
          </Table>
        )}
        <div className="flex gap-2">
          {pageCursor && <Button disabled={loading} onClick={() => setPageCursor(null)}>Trang đầu</Button>}
          {audit.next_cursor && <Button disabled={loading} onClick={() => setPageCursor(audit.next_cursor)}>Trang sau</Button>}
        </div>
      </Card>}
    </div>
  )
}
