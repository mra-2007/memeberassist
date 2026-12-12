import { useEffect, useRef, useState } from 'react'
import { animate, useInView, useReducedMotion } from 'motion/react'

interface CountUpProps {
  /** A number, or a formatted string such as "$12,400", "87.5%" or "1.24 s". */
  value: number | string
  duration?: number
  className?: string
}

const NUMBER = /-?[\d,]*\.?\d+/

interface Parts {
  before: string
  after: string
  target: number
  decimals: number
  grouped: boolean
}

function split(text: string): Parts | null {
  const match = text.match(NUMBER)
  if (!match || match.index === undefined) return null
  const raw = match[0]
  const target = Number(raw.replaceAll(',', ''))
  if (!Number.isFinite(target)) return null
  return {
    before: text.slice(0, match.index),
    after: text.slice(match.index + raw.length),
    target,
    decimals: raw.includes('.') ? (raw.split('.')[1]?.length ?? 0) : 0,
    grouped: raw.includes(','),
  }
}

function format(parts: Parts, n: number): string {
  const body = parts.grouped
    ? n.toLocaleString('en-US', {
        minimumFractionDigits: parts.decimals,
        maximumFractionDigits: parts.decimals,
      })
    : n.toFixed(parts.decimals)
  return `${parts.before}${body}${parts.after}`
}

/**
 * Counts up to the number inside `value`, keeping its prefix, suffix and
 * decimal places. Non-numeric strings ("Not available") render as they are.
 * Screen readers always get the final value.
 */
export default function CountUp({ value, duration = 1.2, className }: CountUpProps) {
  const text = String(value)
  const ref = useRef<HTMLSpanElement>(null)
  const inView = useInView(ref, { once: true, margin: '-30px' })
  const reduce = useReducedMotion()
  const [frame, setFrame] = useState<{ text: string; shown: string } | null>(null)

  useEffect(() => {
    const parts = split(text)
    if (!parts || !inView || reduce) return
    const controls = animate(0, parts.target, {
      duration,
      ease: [0.16, 1, 0.3, 1],
      onUpdate: (latest) => setFrame({ text, shown: format(parts, latest) }),
      onComplete: () => setFrame(null),
    })
    return () => controls.stop()
  }, [text, inView, reduce, duration])

  const parts = split(text)
  const waiting = parts !== null && !inView && !reduce
  const shown = frame?.text === text ? frame.shown : waiting ? format(parts, 0) : text

  return (
    <span ref={ref} className={`tabular-nums ${className ?? ''}`}>
      <span aria-hidden="true">{shown}</span>
      <span className="sr-only">{text}</span>
    </span>
  )
}
