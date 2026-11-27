import { useSyncExternalStore } from 'react'
import * as core from './core'
import { seedState } from './seed'
import type { ConsoleState } from './state'

// React side of the console stand-in: one in-memory read model, re-rendered on every change.
core.initConsole(seedState)
let version = 0
core.subscribe(() => void version++)

export function useConsole(): ConsoleState {
  useSyncExternalStore(core.subscribe, () => version)
  return core.getState()
}
