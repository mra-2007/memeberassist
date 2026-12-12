import type { PointerEvent } from 'react'

/** Feeds the pointer position to the `.spotlight` CSS glow. */
export function trackSpotlight(event: PointerEvent<HTMLElement>): void {
  const target = event.currentTarget
  const rect = target.getBoundingClientRect()
  target.style.setProperty('--mx', `${event.clientX - rect.left}px`)
  target.style.setProperty('--my', `${event.clientY - rect.top}px`)
}
