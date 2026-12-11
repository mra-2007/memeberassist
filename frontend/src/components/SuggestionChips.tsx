import { Sparkles } from 'lucide-react'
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
      {suggestions.map((suggestion) => (
        <button
          key={suggestion.kind || suggestion.label}
          type="button"
          disabled={disabled}
          onClick={() => onPick(suggestion.prompt)}
          title={suggestion.prompt}
          className="flex items-center gap-1.5 rounded-full border border-teal-200 bg-teal-50 px-3 py-1.5 text-xs font-medium text-teal-800 hover:bg-teal-100 disabled:cursor-not-allowed disabled:opacity-60"
        >
          <Sparkles size={14} aria-hidden="true" />
          {suggestion.label}
        </button>
      ))}
    </div>
  )
}
