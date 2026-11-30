import { describe, expect, it, vi } from 'vitest'
import { dayLabel, millions, orderDay, quantity, shortTime, vendorInitials, vnd } from './format'

describe('shortTime', () => {
  it('labels a missing timestamp without inventing a date', () => expect(shortTime('')).toBe('Chưa có thời gian cập nhật'))
  it('shows the source date without inferring a business day from the device', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-11-26T10:00:00Z'))
    try { expect(shortTime('2026-11-26T02:05:00Z')).toBe('26/11') } finally { vi.useRealTimers() }
  })
  const now = new Date('2026-11-26T15:00:00+07:00')
  it('shows the clock for today', () => expect(shortTime('2026-11-26T02:05:00Z', now)).toBe('09:05'))
  it('says yesterday', () => expect(shortTime('2026-11-25T16:00:00Z', now)).toBe('Hôm qua'))
  it('shows the date for older', () => expect(shortTime('2026-11-20T02:00:00Z', now)).toBe('20/11'))
})

describe('vnd', () => {
  it('formats with dots and đ', () => expect(vnd(5376000)).toBe('5.376.000đ'))
  it('shows a dash for unknown totals', () => expect(vnd(null)).toBe('—'))
})

describe('dayLabel', () => {
  it('names the weekday and day/month', () => expect(dayLabel('2026-11-26')).toBe('T5 26/11'))
  it('handles Sunday', () => expect(dayLabel('2026-11-29')).toBe('CN 29/11'))
})

describe('millions', () => {
  it('shortens to one decimal', () => expect(millions(31_600_000)).toBe('31,6 tr'))
})

it('orderDay reads the order day in Vietnam time', () => expect(orderDay('2026-11-24T18:30:00Z')).toBe(dayLabel('2026-11-25')))

it('quantity keeps small decimals and trims zeros', () => {
  expect(quantity('0.0001')).toBe('0,0001')
  expect(quantity('120.000000')).toBe('120')
  expect(quantity('2.5')).toBe('2,5')
})

it('vendor initials skip the shared legal form so avatars tell suppliers apart', () => {
  expect(vendorInitials('CÔNG TY TNHH BÁNH MÌ THỦ CÔNG PHỐ XANH')).toBe('BM')
  expect(vendorInitials('CÔNG TY CP CẤP NƯỚC KHU VỰC BẮC')).toBe('CN')
  expect(vendorInitials('Sữa Đồng Xanh')).toBe('SĐ')
  expect(vendorInitials('CÔNG TY TNHH')).toBe('CT')
})
