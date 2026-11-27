// One shared mousemove listener for every animated avatar, throttled to one notify per frame.
type Listener = (x: number, y: number) => void

const listeners = new Set<Listener>()
let x = -1
let y = -1
let frame = 0

function onMove(e: MouseEvent) {
  x = e.clientX
  y = e.clientY
  if (frame) return
  frame = requestAnimationFrame(() => {
    frame = 0
    listeners.forEach((l) => l(x, y))
  })
}

export function subscribePointer(listener: Listener): () => void {
  if (listeners.size === 0) window.addEventListener('mousemove', onMove, { passive: true })
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0) window.removeEventListener('mousemove', onMove)
  }
}

// Where the eyes should sit: pointed at the cursor, at most `range` units, weaker when the cursor is close.
export function gazeOffset(cx: number, cy: number, px: number, py: number, range: [number, number]): [number, number] {
  const dx = px - cx
  const dy = py - cy
  const dist = Math.hypot(dx, dy)
  if (dist < 1) return [0, 0]
  const pull = Math.min(1, dist / 160)
  return [(dx / dist) * range[0] * pull, (dy / dist) * range[1] * pull]
}
