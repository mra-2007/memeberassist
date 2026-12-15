import { useEffect, useRef } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { BookOpenText, ExternalLink, FileText, Quote, X } from 'lucide-react'
import type { ChatSource } from '../types/chat'
import { getSafeUrl } from '../lib/safeUrl'

interface SourcePanelProps {
  sources: ChatSource[]
  activeLabel: string | null
  /** Part of the passage to mark, such as the lines proof mode matched. */
  highlight?: string | null
  onSelect: (label: string) => void
  onClose: () => void
}

const ease = [0.16, 1, 0.3, 1] as const

/**
 * Side panel (bottom sheet on small screens) that shows the document passage
 * behind a citation, so a member can check the answer against its source.
 */
export default function SourcePanel({
  sources,
  activeLabel,
  highlight = null,
  onSelect,
  onClose,
}: SourcePanelProps) {
  const source = sources.find((item) => item.label === activeLabel) ?? null
  const closeRef = useRef<HTMLButtonElement>(null)
  const open = source !== null

  useEffect(() => {
    if (!open) return
    const returnTo = document.activeElement as HTMLElement | null
    closeRef.current?.focus({ preventScroll: true })
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      returnTo?.focus({ preventScroll: true })
    }
  }, [open, onClose])

  const url = source ? getSafeUrl(source.url) : null
  // Slides in from the right on desktop and rises as a sheet on phones.
  const wide = typeof window !== 'undefined' && window.matchMedia('(min-width: 1024px)').matches
  const offset = wide ? { x: 48, y: 0 } : { x: 0, y: 48 }
  const passage = source?.text?.trim()
  const mark = highlight?.trim()
  const at = passage && mark && mark !== passage ? passage.indexOf(mark) : -1

  return (
    <AnimatePresence>
      {source && (
        <div className="fixed inset-0 z-50 flex items-end justify-end lg:items-stretch">
          <motion.div
            key="scrim"
            aria-hidden="true"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.3 }}
            onClick={onClose}
            className="absolute inset-0 bg-[#14231c]/20 backdrop-blur-[2px]"
          />

          <motion.aside
            key="panel"
            role="dialog"
            aria-modal="true"
            aria-labelledby="source-panel-title"
            initial={{ opacity: 0, ...offset }}
            animate={{ opacity: 1, x: 0, y: 0 }}
            exit={{ opacity: 0, ...offset }}
            transition={{ duration: 0.45, ease }}
            className="relative flex max-h-[85dvh] w-full flex-col overflow-hidden rounded-t-3xl border border-white/[0.08] bg-abyss-850 shadow-[0_-24px_60px_-30px_rgb(20_35_28/0.45)] lg:max-h-none lg:w-[26rem] lg:rounded-none lg:rounded-l-3xl lg:border-y-0 lg:border-r-0 lg:shadow-[-24px_0_60px_-30px_rgb(20_35_28/0.45)]"
          >
            <div
              aria-hidden="true"
              className="mx-auto mt-2.5 h-1 w-10 shrink-0 rounded-full bg-abyss-600 lg:hidden"
            />

            <header className="flex items-start gap-3 border-b border-white/[0.07] px-5 pb-4 pt-4 lg:pt-6">
              <span className="flex size-9 shrink-0 items-center justify-center rounded-xl border border-tide-300/25 bg-tide-900 text-tide-300">
                <BookOpenText size={17} aria-hidden="true" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="eyebrow">Source {source.label}</p>
                <h2
                  id="source-panel-title"
                  className="display mt-0.5 text-lg leading-snug text-ink-50"
                >
                  {source.title}
                </h2>
              </div>
              <button
                ref={closeRef}
                type="button"
                onClick={onClose}
                aria-label="Close source"
                className="rounded-lg border border-transparent p-2 text-ink-400 transition hover:border-white/10 hover:bg-white/5 hover:text-ink-100"
              >
                <X size={16} />
              </button>
            </header>

            <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5">
              <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-xs">
                {source.section && (
                  <>
                    <dt className="text-ink-400">Section</dt>
                    <dd className="text-ink-100">{source.section}</dd>
                  </>
                )}
                {source.page !== null && (
                  <>
                    <dt className="text-ink-400">Page</dt>
                    <dd className="tabular-nums text-ink-100">{source.page}</dd>
                  </>
                )}
              </dl>

              <AnimatePresence mode="wait">
                <motion.figure
                  key={source.label}
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -6 }}
                  transition={{ duration: 0.3, ease }}
                  className="mt-5"
                >
                  {passage ? (
                    <blockquote className="relative rounded-2xl border border-white/[0.07] border-l-tide-400 border-l-[3px] bg-abyss-900 px-4 py-4 text-[0.88rem] leading-relaxed text-ink-100">
                      <Quote size={16} aria-hidden="true" className="mb-2 text-signal-400" />
                      <p className="whitespace-pre-wrap break-words">
                        {at >= 0 && mark ? (
                          <>
                            {passage.slice(0, at)}
                            <mark
                              data-proof-evidence
                              className="rounded-[4px] bg-tide-400/20 px-0.5 text-inherit shadow-[inset_0_-2px_0_rgb(23_176_114/0.55)]"
                            >
                              {mark}
                            </mark>
                            {passage.slice(at + mark.length)}
                          </>
                        ) : (
                          passage
                        )}
                      </p>
                      {at >= 0 && (
                        <p className="mt-3 text-[0.7rem] text-tide-300">
                          Highlighted: the lines proof mode found closest to the sentence you
                          selected.
                        </p>
                      )}
                    </blockquote>
                  ) : (
                    <p className="rounded-2xl border border-dashed border-white/[0.12] px-4 py-4 text-xs leading-relaxed text-ink-400">
                      The quoted passage is not available for this answer. Open the document to read
                      {source.page !== null ? ` page ${source.page}` : ' the cited section'}.
                    </p>
                  )}
                  <figcaption className="mt-2 text-[0.7rem] text-ink-500">
                    The text the answer was based on, as retrieved from the document.
                  </figcaption>
                </motion.figure>
              </AnimatePresence>

              {url && (
                <a
                  href={url}
                  target="_blank"
                  rel="noopener noreferrer"
                  referrerPolicy="no-referrer"
                  className="btn-ghost group mt-5 w-full justify-center px-3 py-2.5 text-xs"
                >
                  <FileText size={14} aria-hidden="true" />
                  Open the original document
                  <ExternalLink
                    size={12}
                    aria-hidden="true"
                    className="transition group-hover:-translate-y-0.5 group-hover:translate-x-0.5"
                  />
                </a>
              )}
            </div>

            {sources.length > 1 && (
              <nav
                aria-label="Other sources in this answer"
                className="flex shrink-0 gap-1.5 overflow-x-auto border-t border-white/[0.07] px-5 py-3"
              >
                {sources.map((item) => {
                  const active = item.label === source.label
                  return (
                    <button
                      key={item.label}
                      type="button"
                      aria-pressed={active}
                      title={item.title}
                      onClick={() => onSelect(item.label)}
                      className={`shrink-0 rounded-lg border px-2.5 py-1 font-mono text-[0.7rem] font-semibold transition ${
                        active
                          ? 'border-tide-400 bg-tide-400 text-[#f7f5f0]'
                          : 'border-white/[0.1] text-ink-300 hover:border-tide-300/50 hover:text-tide-300'
                      }`}
                    >
                      {item.label}
                    </button>
                  )
                })}
              </nav>
            )}
          </motion.aside>
        </div>
      )}
    </AnimatePresence>
  )
}
