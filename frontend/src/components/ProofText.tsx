import { Fragment } from 'react'
import type { ReactNode } from 'react'
import { Check, ShieldCheck } from 'lucide-react'
import CitedText from './CitedText'
import type { ChatSource, ProofResult, ProofSentence } from '../types/chat'

interface ProofTextProps {
  text: string
  sources: ChatSource[]
  proof: ProofResult | null | undefined
  activeLabel: string | null
  /** Open a source; `highlight` is the passage slice to mark, when known. */
  onOpen: (label: string, highlight?: string) => void
}

function describe(sentence: ProofSentence, sources: ChatSource[]): string {
  const label = sentence.label ?? sentence.labels[0] ?? ''
  const title = sources.find((source) => source.label === label)?.title
  const where = title ? `${label} (${title})` : label
  if (sentence.status === 'verified') return `Verified: ${where} supports this sentence.`
  if (sentence.reason === 'figure_missing') {
    return `Not verified: a figure in this sentence does not appear in ${where}. Check the source.`
  }
  return `Not verified: ${where} does not clearly say this. Check the source or ask a person.`
}

function ProofMark({
  sentence,
  sources,
  onOpen,
}: {
  sentence: ProofSentence
  sources: ChatSource[]
  onOpen: ProofTextProps['onOpen']
}) {
  const label = sentence.label ?? sentence.labels[0]
  const verified = sentence.status === 'verified'
  const description = describe(sentence, sources)
  return (
    <button
      type="button"
      onClick={() => label && onOpen(label, sentence.evidence || undefined)}
      aria-label={description}
      title={description}
      data-proof={sentence.status}
      className={`mx-[2px] inline-flex size-[1.05rem] -translate-y-[0.08em] items-center justify-center rounded-full align-middle transition duration-200 hover:scale-110 ${
        verified
          ? 'bg-tide-500 text-[#f7f5f0] shadow-[0_0_0_2px_rgb(23_176_114/0.18)]'
          : 'border border-dashed border-ink-400 text-ink-400 hover:border-ink-300 hover:text-ink-300'
      }`}
    >
      {verified ? (
        <Check size={11} strokeWidth={3.2} aria-hidden="true" />
      ) : (
        <span aria-hidden="true" className="text-[0.6rem] font-bold leading-none">
          ?
        </span>
      )}
    </button>
  )
}

/**
 * An answer with proof mode's marks: a tick after each sentence its cited
 * passage supports, a dashed mark after one it does not clearly support.
 * Clicking a mark opens the passage with the matching lines highlighted.
 * Without proof data it renders exactly like CitedText.
 */
export default function ProofText({ text, sources, proof, activeLabel, onOpen }: ProofTextProps) {
  const cited = (part: string, key: string) => (
    <CitedText
      key={key}
      text={part}
      sources={sources}
      activeLabel={activeLabel}
      onOpen={(label) => onOpen(label)}
    />
  )
  if (!proof || proof.sentences.length === 0) return cited(text, 'all')

  const parts: ReactNode[] = []
  let cursor = 0
  proof.sentences.forEach((sentence, index) => {
    const at = text.indexOf(sentence.text, cursor)
    if (at < 0) return
    const end = at + sentence.text.length
    if (at > cursor) parts.push(cited(text.slice(cursor, at), `t-${index}`))
    parts.push(
      <Fragment key={`s-${index}`}>
        {cited(sentence.text, `c-${index}`)}
        <ProofMark sentence={sentence} sources={sources} onOpen={onOpen} />
      </Fragment>,
    )
    cursor = end
  })
  if (cursor < text.length) parts.push(cited(text.slice(cursor), 'tail'))
  return <>{parts}</>
}

/** One line under an answer: how many of its sentences proof mode verified. */
export function ProofSummary({ proof }: { proof: ProofResult | null | undefined }) {
  if (!proof || proof.checked === 0) return null
  const all = proof.verified === proof.checked
  return (
    <p
      className="mt-2 inline-flex items-center gap-1.5 text-[0.72rem] text-ink-400"
      title={`Checked on this server by a local language-inference model (${proof.model}) in ${proof.ms} ms. It compares each sentence with the passage it cites; it does not change the answer.`}
    >
      <ShieldCheck
        size={13}
        aria-hidden="true"
        className={all ? 'text-tide-400' : 'text-signal-400'}
      />
      <span>
        Proof mode: {proof.verified} of {proof.checked}{' '}
        {proof.checked === 1 ? 'statement' : 'statements'} verified against your plan documents
      </span>
    </p>
  )
}
