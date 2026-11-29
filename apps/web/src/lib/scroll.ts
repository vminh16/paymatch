// scrollIntoView can also move overflow-hidden ancestors and strand the app header.
export function scrollWithin(element: Element | null, block: 'nearest' | 'start' | 'center' = 'nearest', container?: HTMLElement | null, behavior: ScrollBehavior = 'auto') {
  if (!element) return
  let viewport = container ?? element.parentElement
  if (container === undefined) {
    while (viewport && !/^(auto|scroll)$/.test(getComputedStyle(viewport).overflowY)) viewport = viewport.parentElement
  }
  if (!viewport) return
  const target = element.getBoundingClientRect()
  const top = viewport.getBoundingClientRect().top + viewport.clientTop
  const bottom = top + viewport.clientHeight
  const delta = block === 'start' ? target.top - top
    : block === 'center' ? (target.top + target.bottom - top - bottom) / 2
    : target.top < top ? target.top - top : target.bottom > bottom ? target.bottom - bottom : 0
  if (behavior === 'auto') viewport.scrollTop += delta
  else viewport.scrollTo({ top: viewport.scrollTop + delta, behavior })
}
