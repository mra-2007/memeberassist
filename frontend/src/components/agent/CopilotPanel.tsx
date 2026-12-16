import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import {
  Sparkles,
  FileText,
  Database,
  Send,
  RotateCcw,
  Copy,
  Check,
  AlertTriangle,
  ListChecks,
  Target,
} from 'lucide-react'
import { getCopilot, sendAgentReply, writeDraft } from '../../lib/agent'
import type { CaseBrief, DraftReply, DraftSource, Handoff } from '../../types/agent'

interface CopilotPanelProps {
  handoff: Handoff
  onSent: (updated: Handoff) => void
}

const ease = [0.16, 1, 0.3, 1] as const

function statusTone(status: string): string {
  if (status === 'DENIED') return 'border-ember-400/35 bg-ember-500/10 text-ember-300'
  if (status === 'PAID' || status === 'APPROVED')
    return 'border-kelp-400/35 bg-kelp-500/10 text-kelp-300'
  return 'border-signal-400/35 bg-signal-400/10 text-signal-300'
}

function StatusChip({ status }: { status: string }) {
  return (
    <span className={`chip !py-0.5 text-[0.68rem] ${statusTone(status)}`}>
      {status.replaceAll('_', ' ').toLowerCase()}
    </span>
  )
}

function SourceChip({
  source,
  open,
  onToggle,
}: {
  source: DraftSource
  open: boolean
  onToggle: () => void
}) {
  const Icon = source.kind === 'record' ? Database : FileText

  return (
    <button
      type="button"
      aria-expanded={open}
      onClick={onToggle}
      className={`chip !py-1 text-[0.7rem] transition-colors ${
        open
          ? 'border-tide-300/50 bg-tide-400/15 text-tide-100'
          : source.cited
            ? 'border-tide-300/30 bg-tide-400/[0.07] text-tide-200 hover:border-tide-300/50'
            : 'border-white/10 bg-white/[0.03] text-ink-400 hover:text-ink-200'
      }`}
    >
      <Icon size={12} aria-hidden="true" />
      <span className="font-mono font-semibold">{source.label}</span>
      <span className="max-w-[16rem] truncate">{source.title}</span>
    </button>
  )
}

function Brief({ brief }: { brief: CaseBrief }) {
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <div className="rounded-xl border border-white/[0.06] bg-white/[0.025] p-4">
        <p className="eyebrow flex items-center gap-2">
          <Target size={13} aria-hidden="true" />
          Member wants
        </p>
        <p className="mt-2 text-sm leading-relaxed text-ink-100">{brief.issue}</p>
        <p className="mt-3 text-xs text-ink-400">
          {brief.member.plan
            ? `${brief.member.plan}${brief.member.plan_type ? ` · ${brief.member.plan_type}` : ''}`
            : 'No plan on record'}
          {brief.member.synthetic && (
            <span className="ml-2 rounded-full border border-white/10 px-2 py-0.5 text-[0.62rem] uppercase tracking-wide text-ink-500">
              Synthetic demo data
            </span>
          )}
        </p>
      </div>

      <div className="rounded-xl border border-white/[0.06] bg-white/[0.025] p-4">
        <p className="eyebrow flex items-center gap-2">
          <ListChecks size={13} aria-hidden="true" />
          Already tried
        </p>
        {brief.tried.length === 0 ? (
          <p className="mt-2 text-sm text-ink-400">Nothing recorded before the handoff.</p>
        ) : (
          <ol className="mt-2 space-y-1.5 text-sm text-ink-200">
            {brief.tried.map((step, index) => (
              <li key={`${step}-${index}`} className="flex gap-2">
                <span className="mt-[0.45rem] size-1.5 shrink-0 rounded-full bg-tide-300/70" />
                <span>{step}</span>
              </li>
            ))}
          </ol>
        )}
        {(brief.thumbs_down > 0 || brief.tool_failures.length > 0) && (
          <p className="mt-3 text-xs text-signal-300">
            {brief.thumbs_down > 0 && `${brief.thumbs_down} thumbs-down. `}
            {brief.tool_failures.length > 0 && `Failed: ${brief.tool_failures.join(', ')}.`}
          </p>
        )}
      </div>

      <div className="rounded-xl border border-white/[0.06] bg-white/[0.025] p-4 lg:col-span-2">
        <p className="eyebrow">Claims and prior authorizations to check</p>
        {brief.claims.length === 0 && brief.prior_auths.length === 0 ? (
          <p className="mt-2 text-sm text-ink-400">No denied, pending or mentioned items.</p>
        ) : (
          <ul className="mt-2 divide-y divide-white/[0.05]">
            {brief.claims.map((claim) => (
              <li key={claim.claim_id} className="py-2.5 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs text-ink-300">{claim.claim_id}</span>
                  <StatusChip status={claim.status} />
                  {claim.mentioned && (
                    <span className="text-[0.68rem] font-semibold text-tide-300">
                      mentioned in chat
                    </span>
                  )}
                  <span className="ml-auto text-xs text-ink-400">
                    {claim.service_date} · billed {claim.billed} · owes {claim.member_owes}
                  </span>
                </div>
                <p className="mt-1 text-ink-200">{claim.service}</p>
                {claim.denial_reason && (
                  <p className="mt-0.5 text-xs text-ember-300">{claim.denial_reason}</p>
                )}
              </li>
            ))}
            {brief.prior_auths.map((pa) => (
              <li key={pa.pa_id} className="py-2.5 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs text-ink-300">{pa.pa_id}</span>
                  <StatusChip status={pa.status} />
                  {pa.mentioned && (
                    <span className="text-[0.68rem] font-semibold text-tide-300">
                      mentioned in chat
                    </span>
                  )}
                  <span className="ml-auto text-xs text-ink-400">submitted {pa.submitted_at}</span>
                </div>
                <p className="mt-1 text-ink-200">Prior authorization · {pa.service}</p>
                {pa.missing_items.length > 0 && (
                  <p className="mt-0.5 text-xs text-signal-300">
                    Missing: {pa.missing_items.join(', ')}
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}

/** Agent copilot: rule-based case brief plus a cited, editable draft reply. */
export default function CopilotPanel({ handoff, onSent }: CopilotPanelProps) {
  const [brief, setBrief] = useState<CaseBrief | null>(null)
  const [draft, setDraft] = useState<DraftReply | null>(null)
  const [text, setText] = useState('')
  const [loading, setLoading] = useState(true)
  const [drafting, setDrafting] = useState(false)
  const [sending, setSending] = useState(false)
  const [copied, setCopied] = useState(false)
  const [openSource, setOpenSource] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [sentNotice, setSentNotice] = useState('')

  const resolved = handoff.status === 'resolved'

  useEffect(() => {
    const controller = new AbortController()
    let active = true

    async function load() {
      setLoading(true)
      setError(null)
      setSentNotice('')
      setOpenSource(null)

      try {
        const view = await getCopilot(handoff.id, controller.signal)
        if (!active) return

        setBrief(view.brief)
        setDraft(view.draft)
        setText(view.draft?.text ?? '')
        setLoading(false)

        if (!view.draft && handoff.status !== 'resolved') {
          setDrafting(true)
          const written = await writeDraft(handoff.id)
          if (!active) return
          setDraft(written)
          setText(written.text)
        }
      } catch (err) {
        if (!active || controller.signal.aborted) return
        setError(err instanceof Error ? err.message : 'Copilot unavailable.')
      } finally {
        if (active) {
          setLoading(false)
          setDrafting(false)
        }
      }
    }

    void load()

    return () => {
      active = false
      controller.abort()
    }
  }, [handoff.id, handoff.status])

  async function handleSend() {
    if (!text.trim() || sending || resolved) return
    setSending(true)
    setError(null)

    try {
      const updated = await sendAgentReply(handoff.id, text)
      onSent(updated)
      setSentNotice('Reply sent to the member’s chat.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to send the reply.')
    } finally {
      setSending(false)
    }
  }

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }

  const shown = draft?.sources.find((source) => source.label === openSource) ?? null

  return (
    <motion.section
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, ease }}
      aria-label="Agent copilot"
      className="relative mt-3 overflow-hidden rounded-xl border border-tide-300/20 bg-gradient-to-b from-tide-400/[0.06] to-transparent p-4 lg:p-5"
    >
      <span
        aria-hidden="true"
        className="absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-tide-300 to-transparent"
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="eyebrow flex items-center gap-2 !text-tide-300">
          <Sparkles size={13} aria-hidden="true" />
          Agent copilot
        </p>
        <span className="text-[0.68rem] text-ink-500">
          Brief from records · draft from one model call · checked before you see it
        </span>
      </div>

      {error && (
        <p role="alert" className="mt-3 flex items-center gap-2 text-sm text-ember-300">
          <AlertTriangle size={15} aria-hidden="true" />
          {error}
        </p>
      )}

      <div className="mt-3">
        {loading || !brief ? (
          <div role="status" className="grid gap-3 lg:grid-cols-2">
            <span className="sr-only">Loading case brief...</span>
            <div className="skeleton h-28" />
            <div className="skeleton h-28" />
          </div>
        ) : (
          <Brief brief={brief} />
        )}
      </div>

      <div className="mt-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="font-semibold text-ink-50">Draft reply</h4>
          {draft && (
            <span
              className={`chip !py-0.5 text-[0.68rem] ${
                draft.source === 'model'
                  ? 'border-kelp-400/35 bg-kelp-500/10 text-kelp-300'
                  : 'border-signal-400/35 bg-signal-400/10 text-signal-300'
              }`}
            >
              {draft.source === 'model'
                ? `Passed output guard · ${draft.cited.length} cited`
                : 'Template'}
            </span>
          )}
        </div>

        {draft?.note && <p className="mt-1 text-xs text-signal-300">{draft.note}</p>}

        {drafting ? (
          <div role="status" className="mt-2">
            <span className="sr-only">Writing a draft...</span>
            <div className="skeleton h-32" />
            <p className="mt-2 text-xs text-ink-400">Writing a cited draft…</p>
          </div>
        ) : resolved && !draft ? (
          <p className="mt-2 text-sm text-ink-400">This request is resolved.</p>
        ) : (
          <>
            <label htmlFor={`copilot-reply-${handoff.id}`} className="sr-only">
              Reply to the member
            </label>
            <textarea
              id={`copilot-reply-${handoff.id}`}
              value={text}
              disabled={resolved || sending}
              onChange={(event) => setText(event.target.value)}
              rows={6}
              maxLength={2000}
              className="mt-2 w-full resize-y rounded-xl border border-white/[0.08] bg-abyss-950/60 p-3.5 text-sm leading-relaxed text-ink-100 outline-none transition-colors focus:border-tide-300/50"
            />

            {draft && draft.sources.length > 0 && (
              <div className="mt-2">
                <p className="text-[0.68rem] text-ink-500">
                  Sources (highlighted ones are cited; markers like [S2] are removed when sent)
                </p>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {draft.sources.map((source) => (
                    <SourceChip
                      key={source.label}
                      source={source}
                      open={openSource === source.label}
                      onToggle={() =>
                        setOpenSource((current) => (current === source.label ? null : source.label))
                      }
                    />
                  ))}
                </div>
                <AnimatePresence>
                  {shown && (
                    <motion.div
                      key={shown.label}
                      initial={{ opacity: 0, height: 0 }}
                      animate={{ opacity: 1, height: 'auto' }}
                      exit={{ opacity: 0, height: 0 }}
                      transition={{ duration: 0.25 }}
                      className="overflow-hidden"
                    >
                      <div className="mt-2 rounded-xl border border-white/[0.06] bg-abyss-950/50 p-3 text-xs leading-relaxed text-ink-200">
                        <p className="font-semibold text-ink-50">
                          [{shown.label}] {shown.title}
                          {shown.page !== null && ` · page ${shown.page}`}
                        </p>
                        <p className="mt-1 whitespace-pre-wrap">{shown.text}</p>
                        {shown.url && (
                          <a
                            href={shown.url}
                            target="_blank"
                            rel="noreferrer"
                            className="mt-1 inline-block text-tide-300 hover:underline"
                          >
                            Open source
                          </a>
                        )}
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            )}

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={resolved || sending || !text.trim()}
                onClick={() => void handleSend()}
                className="btn-primary px-4 py-2.5 text-sm"
              >
                <Send size={16} aria-hidden="true" />
                {sending ? 'Sending...' : 'Send to member'}
              </button>
              <button
                type="button"
                disabled={!draft || text === draft.text}
                onClick={() => draft && setText(draft.text)}
                className="btn-ghost px-3 py-2.5 text-sm"
              >
                <RotateCcw size={15} aria-hidden="true" />
                Reset draft
              </button>
              <button
                type="button"
                disabled={!text}
                onClick={() => void handleCopy()}
                className="btn-ghost px-3 py-2.5 text-sm"
              >
                {copied ? (
                  <Check size={15} aria-hidden="true" />
                ) : (
                  <Copy size={15} aria-hidden="true" />
                )}
                {copied ? 'Copied' : 'Copy'}
              </button>
              {sentNotice && (
                <span role="status" className="text-xs font-semibold text-kelp-300">
                  {sentNotice}
                </span>
              )}
            </div>
          </>
        )}
      </div>
    </motion.section>
  )
}
