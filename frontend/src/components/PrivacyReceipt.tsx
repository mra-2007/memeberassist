import { useId, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { ChevronDown, ShieldCheck, ShieldAlert } from 'lucide-react'
import type { DoneEvent } from '../types/chat'

/** What the gateway counted for one answer (`privacy` in the done event). Counts only, no values. */
export interface PrivacyReceiptData {
  hidden: number
  hidden_types: Record<string, number>
  protected_in_chat: number
  ai_calls: number
  raw_sent_to_ai: number
  providers: string[]
  local_only: boolean
  tools: string[]
  stored: string
  audit_id: number | null
  audit_hash: string | null
  check: string
}

const TYPE_NAMES: Record<string, string> = {
  PERSON: 'name',
  MEMBER_ID: 'member ID',
  CLAIM: 'claim number',
  PHONE: 'phone number',
  EMAIL: 'email',
  ADDRESS: 'address',
  DATE: 'date',
  SSN: 'SSN',
  NPI: 'NPI',
}

const PROVIDER_NAMES: Record<string, string> = {
  gemini: 'Gemini',
  gemini_lite: 'Gemini Lite',
  groq: 'Groq',
  groq_fast: 'Groq',
  openrouter: 'OpenRouter',
  ollama: 'local model',
}

/** Reads the receipt from a reply; servers that send none give null. */
function receiptOf(response: DoneEvent | undefined): PrivacyReceiptData | null {
  const raw = (response as { privacy?: unknown } | undefined)?.privacy
  if (typeof raw !== 'object' || raw === null) return null
  const r = raw as PrivacyReceiptData
  if (typeof r.hidden !== 'number' || typeof r.raw_sent_to_ai !== 'number') return null
  return r
}

function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? '' : 's'}`
}

function typeList(types: Record<string, number>): string {
  return Object.entries(types)
    .map(([type, count]) =>
      plural(count, TYPE_NAMES[type] ?? type.toLowerCase().replace(/_/g, ' ')),
    )
    .join(', ')
}

/** A short, verifiable privacy note under each answer: what was hidden, what the AI saw, where it is logged. */
export default function PrivacyReceipt({ response }: { response: DoneEvent | undefined }) {
  const receipt = receiptOf(response)
  const [open, setOpen] = useState(false)
  const panelId = useId()
  if (!receipt) return null

  const clean = receipt.raw_sent_to_ai === 0
  const Icon = clean ? ShieldCheck : ShieldAlert
  const providers = [...new Set(receipt.providers.map((p) => PROVIDER_NAMES[p] ?? p))]

  const summary = [
    `${plural(receipt.hidden, 'detail')} hidden`,
    `${receipt.raw_sent_to_ai} sent to AI`,
    receipt.audit_id != null ? `audit #${receipt.audit_id}` : null,
  ]
    .filter(Boolean)
    .join(' · ')

  return (
    <div className="mt-3" data-testid="privacy-receipt">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((value) => !value)}
        className={`group inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[0.72rem] font-medium transition ${
          clean
            ? 'border-kelp-400/30 bg-kelp-500/[0.07] text-kelp-300 hover:border-kelp-400/55'
            : 'border-ember-400/40 bg-ember-500/10 text-ember-300 hover:border-ember-400/60'
        }`}
      >
        <Icon size={13} aria-hidden="true" />
        <span className="font-semibold">Privacy receipt</span>
        <span className="text-ink-400">· {summary}</span>
        <ChevronDown
          size={13}
          aria-hidden="true"
          className={`transition ${open ? 'rotate-180' : ''}`}
        />
      </button>

      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            id={panelId}
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
            className="overflow-hidden"
          >
            <dl className="mt-2 grid max-w-md grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 rounded-xl border border-white/[0.08] bg-white/[0.03] px-4 py-3 text-xs">
              <dt className="text-ink-400">Hidden before AI</dt>
              <dd>
                {receipt.hidden === 0
                  ? 'No personal details in your message'
                  : typeList(receipt.hidden_types)}
                {receipt.protected_in_chat > 0 &&
                  ` (${plural(receipt.protected_in_chat, 'detail')} protected in this chat)`}
              </dd>

              <dt className="text-ink-400">Sent to AI</dt>
              <dd>
                {receipt.ai_calls === 0
                  ? 'No AI call was made'
                  : `${plural(receipt.ai_calls, 'request')}${
                      providers.length ? ` to ${providers.join(', ')}` : ''
                    }, ${
                      clean
                        ? 'none containing your real details'
                        : `${plural(receipt.raw_sent_to_ai, 'real detail')} found`
                    }`}
                {receipt.local_only && ' (stayed on this server)'}
              </dd>

              {receipt.tools.length > 0 && (
                <>
                  <dt className="text-ink-400">Your records</dt>
                  <dd>
                    Looked up by the app; the AI saw masked results (
                    {receipt.tools.join(', ').replace(/_/g, ' ')})
                  </dd>
                </>
              )}

              <dt className="text-ink-400">Stored</dt>
              <dd>Masked text only</dd>

              {receipt.audit_id != null && (
                <>
                  <dt className="text-ink-400">Audit log</dt>
                  <dd>
                    Entry #{receipt.audit_id}
                    {receipt.audit_hash && (
                      <span className="ml-1 font-mono text-[0.68rem] text-ink-400">
                        {receipt.audit_hash}…
                      </span>
                    )}
                  </dd>
                </>
              )}
            </dl>
            <p className="mt-1.5 max-w-md text-[0.68rem] text-ink-400">
              Counted for this answer: every AI request was checked word for word against your
              record ({receipt.check}, not AI).
            </p>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
