import { expect, it } from 'vitest'
import registry from '../../../../services/core/src/core/tools/domain/registry.py?raw'
import { toolLabel } from './labels'

it('gives every tool seeded into control.tools its own Vietnamese label', () => {
  // seed_tools persists V1_TOOL_SPECS from this registry, including question tools.
  const ids = [...registry.matchAll(/tool_id="([a-z_]+)"/g)].map((match) => match[1])
  expect(ids.length).toBeGreaterThan(0)
  const labels = ids.map(toolLabel)
  expect(labels).not.toContain('Công cụ kiểm tra')
  expect(new Set(labels).size).toBe(ids.length)
  expect(toolLabel('daily_digest')).toBe('Tổng hợp tình hình trong ngày')
})

it('preserves labels used by emergency switches and evidence traces', () => {
  expect(toolLabel('invoices')).toBe('Đọc hóa đơn')
  expect(toolLabel('tax_id_lookup')).toBe('Tra cứu mã số thuế')
  expect(toolLabel('unknown_tool')).toBe('Công cụ kiểm tra')
})
