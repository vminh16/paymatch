import { describe, expect, it } from 'vitest'
import { splitCitations } from './citations'

describe('splitCitations', () => {
  it('marks only cited values', () => {
    expect(splitCitations('giá 560đ, tăng +21,7%', ['560đ', '+21,7%'])).toEqual([
      { text: 'giá ', cited: false },
      { text: '560đ', cited: true },
      { text: ', tăng ', cited: false },
      { text: '+21,7%', cited: true },
    ])
  })

  it('prefers the longer value when values overlap', () => {
    const segs = splitCitations('1.000 cái/thùng', ['1.000', '1.000 cái/thùng'])
    expect(segs).toEqual([{ text: '1.000 cái/thùng', cited: true }])
  })

  it('returns plain text when nothing is cited', () => {
    expect(splitCitations('xin chào', [])).toEqual([{ text: 'xin chào', cited: false }])
  })
})

it('does not cite numeric fragments inside integers or grouped decimals', () => {
  expect(splitCitations('420042 42.000 1,42 42', ['42'])).toEqual([
    { text: '420042 42.000 1,42 ', cited: false }, { text: '42', cited: true },
  ])
})
