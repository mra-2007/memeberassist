import { motion } from 'motion/react'
import { ArrowUpRight } from 'lucide-react'
import type { DoneEvent } from '../types/chat'

/** One next-step chip, as the gateway sends it in the `done` event. */
export interface Suggestion {
  kind: string
  label: string
  prompt: string
}

/** Reads the chips from a reply; older servers that send none give an empty list. */
function suggestionsOf(response: DoneEvent | undefined): Suggestion[] {
  const raw = (response as { suggestions?: unknown } | undefined)?.suggestions
  if (!Array.isArray(raw)) return []

  return raw
    .filter(
      (item): item is Suggestion =>
        typeof item === 'object' &&
        item !== null &&
        typeof (item as Suggestion).label === 'string' &&
        typeof (item as Suggestion).prompt === 'string',
    )
    .slice(0, 2)
}

interface SuggestionChipsProps {
  response: DoneEvent | undefined
  disabled: boolean
  onPick: (prompt: string) => void
}

/** Proactive next-step chips shown under the latest answer (Phase 13). */
export default function SuggestionChips({ response, disabled, onPick }: SuggestionChipsProps) {
  const suggestions = suggestionsOf(response)
  if (suggestions.length === 0) return null

  return (
    <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="Suggested next steps">
      {suggestions.map((suggestion, index) => (
        <motion.button
          key={suggestion.kind || suggestion.label}
          type="button"
          disabled={disabled}
          onClick={() => onPick(suggestion.prompt)}
          title={suggestion.prompt}
          initial={{ opacity: 0, y: 8, scale: 0.95 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ delay: 0.35 + index * 0.08, duration: 0.4 }}
          whileHover={{ y: -2 }}
          whileTap={{ scale: 0.96 }}
          className="group flex items-center gap-1.5 rounded-full border border-tide-300/30 bg-tide-400/[0.08] px-3.5 py-1.5 text-xs font-semibold text-tide-200 shadow-[0_0_0_0_rgba(53,208,138,0)] transition-[background,border-color,box-shadow] hover:border-tide-300/60 hover:bg-tide-400/15 hover:shadow-[0_0_24px_-6px_rgba(53,208,138,0.6)] disabled:cursor-not-allowed disabled:opacity-60"
        >
          {suggestion.label}
          <ArrowUpRight
            size={14}
            aria-hidden="true"
            className="transition group-hover:-translate-y-0.5 group-hover:translate-x-0.5"
          />
        </motion.button>
      ))}
    </div>
  )
}
