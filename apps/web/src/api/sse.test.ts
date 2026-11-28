import { describe, expect, it } from 'vitest'
import { parseFrame } from './sse'

describe('parseFrame', () => {
  it('reads event, id and JSON data; skips keep-alive comments', () => {
    expect(parseFrame('event: invoice.status_changed\nid: evt_1\ndata: {"invoice_id":"inv_1","to":"paid"}')).toEqual({ event: 'invoice.status_changed', id: 'evt_1', data: { invoice_id: 'inv_1', to: 'paid' } })
    expect(parseFrame(': keep-alive')).toBeNull()
  })
})
