/// <reference types="node" />
import { beforeEach, expect, test, vi } from 'vitest'
import type { Page } from '@playwright/test'

vi.mock('node:fs/promises', async (original) => {
  const fs = await original<typeof import('node:fs/promises')>()
  return { readFile: () => fs.readFile(`${process.cwd()}/src/demo/samples/1C26TSV_00005511.xml`, 'utf8') }
})

// Exercise the shared upload/effects flow without a server or a browser.
vi.mock('@playwright/test', async () => {
  const { expect } = await import('vitest')
  return {
    expect: (value: unknown, message?: string) => {
      if (typeof value === 'function') return { toPass: () => value() }
      if (value && typeof value === 'object' && 'visible' in value) {
        return { toBeVisible: () => (value as { visible: () => void }).visible() }
      }
      return expect(value, message)
    },
  }
})

beforeEach(() => vi.resetModules())

for (const { analysisStatus, running, finished, fails } of [
  { analysisStatus: 202, running: true, finished: ['Thu quỹ'], fails: false },
  { analysisStatus: 409, running: true, finished: ['Thu quỹ'], fails: false },
  { analysisStatus: 202, running: false, finished: ['Thu quỹ'], fails: true },
  { analysisStatus: 202, running: true, finished: [], fails: true },
]) {
  test(`upload keeps the effects caller's bot observations and gives the analysis command (${analysisStatus}, running=${running}, finished=${finished.length})`, async () => {
    const events: string[] = []
    const visible = vi.fn(() => { events.push('visible') })
    const locator = {
      visible,
      locator: vi.fn(() => locator), getByRole: vi.fn(() => locator),
      getByText: vi.fn(() => locator), filter: vi.fn(() => locator), first: vi.fn(() => locator),
      hover: vi.fn(), click: vi.fn(() => { events.push('open invoice') }),
    }
    const activity = {
      evaluate: vi.fn(async () => ({ bots: ['Thu quỹ'], finished, running })),
      dispose: vi.fn(),
    }
    const post = vi.fn(async (path: string) => {
      events.push(path)
      const status = path.endsWith('/analysis') ? analysisStatus : path === '/m/invoices:upload' ? 202 : 201
      return { status: () => status, ok: () => status < 400, json: async () => ({ conversation_id: 'conversation' }) }
    })
    const page = {
      request: { post }, reload: vi.fn(async () => { events.push('reload') }), evaluate: vi.fn(async () => `h.${Buffer.from(JSON.stringify({ sub: 'owner' })).toString('base64url')}.s`),
      evaluateHandle: vi.fn(async () => { events.push('observe'); return activity }),
      getByRole: vi.fn(() => locator), locator: vi.fn(() => locator), mouse: { move: vi.fn() },
      screenshot: vi.fn(async () => { events.push('screenshot') }),
    }
    const { expectLiveInvestigation } = await import('../../e2e/baseline-helpers')
    const result = expectLiveInvestigation(page as unknown as Page)
    if (fails) await expect(result).rejects.toThrow()
    else await result
    expect(events.indexOf('observe')).toBeLessThan(events.indexOf('open invoice'))
    expect(events.indexOf('open invoice')).toBeLessThan(events.indexOf('/m/conversations/conversation/analysis'))
    expect(events.indexOf('/m/conversations/conversation/analysis')).toBeLessThan(events.indexOf('screenshot'))
    expect(post.mock.calls.map(([path]) => path)).toEqual([
      '/m/invoices:upload', '/m/conversations', '/m/conversations/conversation/messages', '/m/conversations/conversation/analysis',
    ])
    expect(activity.evaluate).toHaveBeenCalledOnce()
    expect(activity.dispose).toHaveBeenCalledOnce()
    expect(page.screenshot).toHaveBeenCalledWith({ path: expect.stringContaining('20-investigation-running.png') })
    expect(locator.getByText).toHaveBeenCalledWith(/^(Xanh|Vàng|Đỏ)$/)
  })
}
