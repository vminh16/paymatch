import { describe, expect, it } from 'vitest'
import { seedConversations } from '../api/mock-data'
import { findThread } from './threads'

const convs = seedConversations()

describe('findThread', () => {
  it('opens an explicit conversation', () => {
    expect(findThread(convs, { botId: 'tax', conversationId: 'conv_water' })?.conversation_id).toBe('conv_water')
  })
  it('reuses the thread for the same bot and invoice', () => {
    expect(findThread(convs, { botId: 'chief-accountant', invoiceId: 'inv_cups_0412' })?.conversation_id).toBe('conv_cups')
  })
  it('reuses a bot thread without invoice only when one exists', () => {
    expect(findThread(convs, { botId: 'branch-operations' })?.conversation_id).toBe('conv_water')
    expect(findThread(convs, { botId: 'tax' })).toBeUndefined()
  })
  it('does not mix invoice threads with plain bot threads', () => {
    expect(findThread(convs, { botId: 'chief-accountant' })).toBeUndefined()
  })
  it('starts fresh when asked', () => {
    expect(findThread(convs, { botId: 'branch-operations', fresh: true })).toBeUndefined()
  })
})
