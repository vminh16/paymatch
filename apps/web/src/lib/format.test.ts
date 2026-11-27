import { describe, expect, it } from 'vitest'
import { dayLabel, millions, shortTime, vnd } from './format'

describe('shortTime', () => {
  const now = new Date(2026, 10, 26, 15, 0)
  it('shows the clock for today', () => expect(shortTime(new Date(2026, 10, 26, 9, 5).toISOString(), now)).toBe('09:05'))
  it('says yesterday', () => expect(shortTime(new Date(2026, 10, 25, 23, 0).toISOString(), now)).toBe('Hôm qua'))
  it('shows the date for older', () => expect(shortTime(new Date(2026, 10, 20, 9, 0).toISOString(), now)).toBe('20/11'))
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
