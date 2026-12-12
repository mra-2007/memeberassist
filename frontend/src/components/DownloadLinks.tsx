import { useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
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
            className="btn-primary px-3.5 py-2 text-xs"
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
            className="btn-ghost group px-3.5 py-2 text-xs"
          >
            <Download
              size={15}
              aria-hidden="true"
              className="transition group-hover:translate-y-0.5"
            />
            {item.label}
          </a>
        ))}
      </div>

      {error && (
        <p role="alert" className="mt-2 text-xs text-ember-300">
          {error}
        </p>
      )}

      <AnimatePresence>
        {letter !== null && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
            className="mt-3 overflow-hidden rounded-2xl border border-white/[0.08] bg-[#f6f3ea] shadow-[0_30px_60px_-30px_rgba(0,0,0,0.9)]"
          >
            <div className="flex items-center justify-between border-b border-black/10 bg-[#ece7da] px-4 py-2.5">
              <span className="text-xs font-semibold text-[#3d3a35]">
                Your appeal letter · Synthetic demo data
              </span>
              <button
                type="button"
                onClick={() => void copyLetter()}
                className="flex items-center gap-1.5 rounded-lg border border-[#0b6a45]/30 bg-[#ffffff99] px-2.5 py-1.5 text-xs font-semibold text-[#0b6a45] transition hover:bg-[#ffffff]"
              >
                {copied ? (
                  <Check size={14} aria-hidden="true" />
                ) : (
                  <Copy size={14} aria-hidden="true" />
                )}
                {copied ? 'Copied' : 'Copy letter'}
              </button>
            </div>
            <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words px-5 py-4 font-serif text-[0.9rem] leading-relaxed text-[#211f1b]">
              {letter}
            </pre>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
