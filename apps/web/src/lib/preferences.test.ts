import { beforeEach, describe, expect, it } from 'vitest'
import { applyPreferences, DEFAULT_PREFERENCES, loadPreferences, savePreferences } from './preferences'

beforeEach(() => localStorage.clear())

describe('preferences', () => {
  it('falls back to defaults for broken or out-of-range stored values', () => {
    localStorage.setItem('paymatch.prefs.u1', '{not json')
    expect(loadPreferences('u1')).toEqual(DEFAULT_PREFERENCES)
    localStorage.setItem('paymatch.prefs.u1', JSON.stringify({ theme: 'neon', accent: 'gold', avatar: { kind: 'photo', photo: 'javascript:alert(1)', color: 'red' } }))
    const p = loadPreferences('u1')
    expect(p.theme).toBe(DEFAULT_PREFERENCES.theme)
    expect(p.accent).toBe(DEFAULT_PREFERENCES.accent)
    expect(p.avatar.photo).toBeNull()
    expect(p.avatar.color).toBe(DEFAULT_PREFERENCES.avatar.color)
  })

  it('round-trips per user and applies theme and accent to the page', () => {
    savePreferences('u1', { ...DEFAULT_PREFERENCES, theme: 'dark', accent: 'pink' })
    expect(loadPreferences('u2')).toEqual(DEFAULT_PREFERENCES)
    const root = document.createElement('div')
    applyPreferences(loadPreferences('u1'), root)
    expect(root.classList.contains('dark')).toBe(true)
    expect(root.style.getPropertyValue('--color-accent')).toBe('#f27cbf')
  })
})
