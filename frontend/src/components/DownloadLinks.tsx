import { Download } from 'lucide-react'
import type { DoneEvent } from '../types/chat'

interface DownloadLink {
  label: string
  url: string
}

/** Files a tool made for the member (e.g. an appeal letter). Same-origin API links only. */
function downloadsOf(response: DoneEvent | undefined): DownloadLink[] {
  const raw = (response as { downloads?: unknown } | undefined)?.downloads
  if (!Array.isArray(raw)) return []

  return raw.filter(
    (item): item is DownloadLink =>
      typeof item === 'object' &&
      item !== null &&
      typeof (item as DownloadLink).label === 'string' &&
      typeof (item as DownloadLink).url === 'string' &&
      (item as DownloadLink).url.startsWith('/api/'),
  )
}

export default function DownloadLinks({ response }: { response: DoneEvent | undefined }) {
  const downloads = downloadsOf(response)
  if (downloads.length === 0) return null

  return (
    <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Downloads">
      {downloads.map((item) => (
        <a
          key={item.url}
          href={item.url}
          download
          className="flex items-center gap-1.5 rounded-lg border border-teal-200 bg-white px-3 py-2 text-xs font-semibold text-teal-700 hover:bg-teal-50"
        >
          <Download size={15} aria-hidden="true" />
          {item.label}
        </a>
      ))}
    </div>
  )
}
