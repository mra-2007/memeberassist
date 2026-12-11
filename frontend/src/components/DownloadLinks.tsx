import { useState } from 'react'
import { Check, Copy, Download, FileText } from 'lucide-react'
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

/** The plain-text version of an appeal letter, served by the same endpoint as the PDF. */
function textUrlOf(downloads: DownloadLink[]): string | null {
  const pdf = downloads.find((item) => /^\/api\/appeals\/\d+\/pdf$/.test(item.url))
  return pdf ? pdf.url.replace(/\/pdf$/, '/txt') : null
}

export default function DownloadLinks({ response }: { response: DoneEvent | undefined }) {
  const downloads = downloadsOf(response)
  const textUrl = textUrlOf(downloads)
  const [letter, setLetter] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [copied, setCopied] = useState(false)

  if (downloads.length === 0) return null

  async function showLetter(): Promise<void> {
    if (!textUrl) return
    setError('')
    try {
      const reply = await fetch(textUrl, { credentials: 'same-origin' })
      if (!reply.ok) throw new Error(await reply.text())
      setLetter(await reply.text())
    } catch {
      setError('The letter could not be loaded. Please try the PDF or Word download.')
    }
  }

  async function copyLetter(): Promise<void> {
    if (letter === null) return
    await navigator.clipboard.writeText(letter)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 2000)
  }

  return (
    <div className="mt-3">
      <div className="flex flex-wrap gap-2" role="group" aria-label="Downloads">
        {textUrl && letter === null && (
          <button
            type="button"
            onClick={() => void showLetter()}
            className="flex items-center gap-1.5 rounded-lg border border-teal-600 bg-teal-600 px-3 py-2 text-xs font-semibold text-white hover:bg-teal-700"
          >
            <FileText size={15} aria-hidden="true" />
            Show the full letter
          </button>
        )}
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

      {error && (
        <p role="alert" className="mt-2 text-xs text-red-700">
          {error}
        </p>
      )}

      {letter !== null && (
        <div className="mt-3 rounded-xl border border-slate-200 bg-white">
          <div className="flex items-center justify-between border-b border-slate-200 px-3 py-2">
            <span className="text-xs font-semibold text-slate-600">
              Your appeal letter · Synthetic demo data
            </span>
            <button
              type="button"
              onClick={() => void copyLetter()}
              className="flex items-center gap-1.5 rounded-lg border border-teal-200 px-2.5 py-1.5 text-xs font-semibold text-teal-700 hover:bg-teal-50"
            >
              {copied ? (
                <Check size={14} aria-hidden="true" />
              ) : (
                <Copy size={14} aria-hidden="true" />
              )}
              {copied ? 'Copied' : 'Copy letter'}
            </button>
          </div>
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words p-3 font-sans text-sm leading-relaxed text-slate-800">
            {letter}
          </pre>
        </div>
      )}
    </div>
  )
}
