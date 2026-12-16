import { FileText, ExternalLink } from 'lucide-react'
import type { ChatSource } from '../types/chat'
import { getSafeUrl } from '../lib/safeUrl'

interface SourceCitationProps {
  source: ChatSource
  /** When given, the chip opens the source panel instead of the document. */
  onOpen?: (label: string) => void
  active?: boolean
}

export default function SourceCitation({ source, onOpen, active = false }: SourceCitationProps) {
  const url = getSafeUrl(source.url)

  const content = (
    <>
      <FileText size={14} className="shrink-0 text-tide-300" aria-hidden="true" />

      <span className="min-w-0 break-words">
        {source.label}: {source.title}
        {source.section && <span className="block text-[11px] text-ink-400">{source.section}</span>}
        {source.page !== null && (
          <span className="tabular-nums text-[10px] text-ink-400">
            {' · Page '}
            {source.page}
          </span>
        )}
      </span>
    </>
  )

  const style =
    'inline-flex max-w-full items-center gap-2 rounded-xl border border-white/[0.08] bg-white/[0.03] px-3 py-2 text-xs text-ink-200'

  if (onOpen) {
    return (
      <button
        type="button"
        onClick={() => onOpen(source.label)}
        aria-pressed={active}
        aria-label={`Show source ${source.label}: ${source.title}`}
        className={`${style} text-left transition hover:-translate-y-0.5 hover:border-tide-300/45 hover:bg-tide-400/10 hover:text-tide-100 ${
          active ? '!border-tide-300/60 !bg-tide-400/10' : ''
        }`}
      >
        {content}
      </button>
    )
  }

  if (!url) {
    return <span className={style}>{content}</span>
  }

  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      referrerPolicy="no-referrer"
      aria-label={`Open source: ${source.title} in a new tab`}
      className={`${style} group transition hover:-translate-y-0.5 hover:border-tide-300/45 hover:bg-tide-400/10 hover:text-tide-100`}
    >
      {content}
      <ExternalLink
        size={12}
        aria-hidden="true"
        className="shrink-0 text-ink-400 transition group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-tide-300"
      />
    </a>
  )
}
