import { Fragment } from 'react'
import type { ReactNode } from 'react'
import type { ChatSource } from '../types/chat'

// Matches "[S1]" and grouped citations such as "[S1, S2]".
const CITATION = /\[(S\d+(?:\s*,\s*S\d+)*)\]/g

interface CitedTextProps {
  text: string
  sources: ChatSource[]
  activeLabel: string | null
  onOpen: (label: string) => void
}

/**
 * Renders an answer with each [S1]/[S2] marker turned into a button that opens
 * the cited passage. Markers that name no known source stay as plain text.
 */
export default function CitedText({ text, sources, activeLabel, onOpen }: CitedTextProps) {
  const known = new Set(sources.map((source) => source.label))
  if (known.size === 0) return <>{text}</>

  const parts: ReactNode[] = []
  let last = 0

  for (const match of text.matchAll(CITATION)) {
    const labels = (match[1] ?? '').split(',').map((label) => label.trim())
    if (!labels.every((label) => known.has(label))) continue

    const start = match.index ?? 0
    if (start > last) parts.push(text.slice(last, start))

    parts.push(
      <span key={`c-${start}`} className="whitespace-nowrap">
        {labels.map((label) => {
          const source = sources.find((item) => item.label === label)
          const active = activeLabel === label
          return (
            <button
              key={label}
              type="button"
              onClick={() => onOpen(label)}
              aria-label={`Show source ${label}: ${source?.title ?? ''}`}
              aria-pressed={active}
              title={source?.title}
              className={`mx-[1px] inline-flex -translate-y-[0.1em] items-center rounded-md border px-1.5 py-px align-baseline font-mono text-[0.68rem] font-semibold tabular-nums transition duration-200 hover:-translate-y-[0.2em] ${
                active
                  ? 'border-tide-400 bg-tide-400 text-[#f7f5f0]'
                  : 'border-tide-300/30 bg-tide-900/70 text-tide-300 hover:border-tide-300/60 hover:bg-tide-400/15'
              }`}
            >
              {label}
            </button>
          )
        })}
      </span>,
    )
    last = start + match[0].length
  }

  if (last < text.length) parts.push(text.slice(last))

  return (
    <>
      {parts.map((part, index) =>
        typeof part === 'string' ? <Fragment key={`t-${index}`}>{part}</Fragment> : part,
      )}
    </>
  )
}
