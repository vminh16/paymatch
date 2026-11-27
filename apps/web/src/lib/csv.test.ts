import { describe, expect, it } from 'vitest'
import { toCsv } from './csv'

describe('toCsv', () => {
  it('starts with a BOM, quotes commas and quotes, keeps numbers plain', () => {
    expect(toCsv([['a,b', 'say "hi"', 1200]])).toBe('﻿"a,b","say ""hi""",1200')
  })
  it('defuses cells that a spreadsheet would run as a formula', () => {
    expect(toCsv([['=HYPERLINK("x")', '+1', '@a', 'ok']])).toBe(`﻿"'=HYPERLINK(""x"")",'+1,'@a,ok`)
  })
})
