import { FileText, ExternalLink } from 'lucide-react'
import type { ChatSource } from '../types/chat'

function getSafeUrl(value: string | null): string | null {
  if (!value) return null

  try {
    const url = new URL(value)

    if (
      (url.protocol === 'https:' || url.protocol === 'http:') &&
      !url.username &&
      !url.password
    ) {
      return url.href
    }

    return null
  } catch {
    return null
  }
}

export default function SourceCitation({
  source,
}: {
  source: ChatSource
}) {
  const url = getSafeUrl(source.url)

  const content = (
    <>
      <FileText size={15} className="shrink-0" />

      <span className="min-w-0 break-words">
        {source.label}: {source.title}

        {source.section && (
          <span className="block text-[11px] text-teal-700">
            {source.section}
          </span>
        )}

        {source.page !== null && (
          <span className="text-[11px]">
            {' · Page '}{source.page}
          </span>
        )}
      </span>
    </>
  )

  const style =
    'inline-flex max-w-full items-center gap-2 rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-xs text-teal-800'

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
      className={`${style} transition hover:border-teal-500 hover:bg-teal-100`}
    >
      {content}
      <ExternalLink size={13} className="shrink-0" />
    </a>
  )
}
