import { useSyncExternalStore } from 'react'

// Language of the public pages (landing, sign-in). English by default; the choice stays on this device.
export type Lang = 'en' | 'vi'
const KEY = 'paymatch.lang'
const listeners = new Set<() => void>()

export function getLang(): Lang {
  return localStorage.getItem(KEY) === 'vi' ? 'vi' : 'en'
}

export function setLang(lang: Lang) {
  localStorage.setItem(KEY, lang)
  document.documentElement.lang = lang
  listeners.forEach((fn) => fn())
}

const subscribe = (fn: () => void) => {
  listeners.add(fn)
  return () => void listeners.delete(fn)
}

export const useLang = (): Lang => useSyncExternalStore(subscribe, getLang)
