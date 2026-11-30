import { displayText } from '../../lib/display-text'
import { useLayoutEffect, useRef } from 'react'
import { scrollWithin } from '../../lib/scroll'

export function ActionFeedback({ message, success = false }: { message: string; success?: boolean }) {
  const ref = useRef<HTMLParagraphElement>(null)
  // Only a new message scrolls, so re-renders never pull the view away from the user.
  useLayoutEffect(() => { scrollWithin(ref.current) }, [message])
  return <p ref={ref} role={success ? 'status' : 'alert'} className={success ? 'mt-2 text-sm text-green' : 'text-[13px] text-red'}>{success ? message : displayText(message)}</p>
}
