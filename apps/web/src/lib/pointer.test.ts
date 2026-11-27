import { describe, expect, it } from 'vitest'
import { gazeOffset } from './pointer'

describe('gazeOffset', () => {
  it('looks straight at a far cursor, capped by range', () => {
    const [x, y] = gazeOffset(0, 0, 1000, 0, [2, 1])
    expect(x).toBeCloseTo(2)
    expect(y).toBeCloseTo(0)
  })

  it('moves less when the cursor is near', () => {
    const [x] = gazeOffset(0, 0, 40, 0, [2, 1])
    expect(x).toBeCloseTo(0.5)
  })

  it('stays centered when the cursor is on the avatar', () => {
    expect(gazeOffset(10, 10, 10, 10, [2, 2])).toEqual([0, 0])
  })
})
