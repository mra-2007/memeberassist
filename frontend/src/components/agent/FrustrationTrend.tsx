import type { HandoffSentiment, Mood } from '../../types/agent'

interface FrustrationTrendProps {
  sentiment?: HandoffSentiment | undefined
  maxFrustration: number
}

const MOOD_STYLE: Record<Mood, { label: string; badge: string; bar: string }> = {
  calm: { label: 'Calm', badge: 'bg-teal-50 text-teal-800', bar: 'bg-teal-500' },
  tense: { label: 'Tense', badge: 'bg-amber-50 text-amber-800', bar: 'bg-amber-500' },
  frustrated: { label: 'Frustrated', badge: 'bg-red-50 text-red-700', bar: 'bg-red-500' },
}

function moodOf(score: number, threshold: number): Mood {
  if (score >= threshold) return 'frustrated'
  if (score >= 0.35) return 'tense'
  return 'calm'
}

/** Phase 16: the member's mood, rolling frustration score and per-message trend. */
export default function FrustrationTrend({ sentiment, maxFrustration }: FrustrationTrendProps) {
  if (!sentiment) {
    return (
      <p className="mt-3 text-xs text-slate-500">
        Maximum frustration score: {maxFrustration.toFixed(2)}
      </p>
    )
  }

  const style = MOOD_STYLE[sentiment.mood] ?? MOOD_STYLE.calm
  const barThreshold = 0.6

  return (
    <div className="mt-4 border-t border-slate-100 pt-4">
      <div className="flex flex-wrap items-center gap-3 text-xs text-slate-600">
        <span className={`rounded-full px-2.5 py-1 font-semibold ${style.badge}`}>
          Mood: {style.label}
        </span>
        <span>Rolling frustration {sentiment.rolling_frustration.toFixed(2)}</span>
        <span>Peak {maxFrustration.toFixed(2)}</span>
      </div>

      {sentiment.trend.length > 0 ? (
        <div
          className="mt-3 flex h-16 items-end gap-1"
          role="img"
          aria-label={`Frustration per member message: ${sentiment.trend
            .map((score) => score.toFixed(2))
            .join(', ')}`}
        >
          {sentiment.trend.map((score, index) => (
            <div
              key={index}
              title={`Message ${index + 1}: ${score.toFixed(2)}`}
              className={`w-3 min-h-[3px] rounded-sm ${MOOD_STYLE[moodOf(score, barThreshold)].bar}`}
              style={{ height: `${Math.max(5, Math.round(score * 100))}%` }}
            />
          ))}
        </div>
      ) : (
        <p className="mt-2 text-xs text-slate-500">No messages were scored by the emotion model.</p>
      )}
      <p className="mt-1 text-[11px] text-slate-400">One bar per member message, oldest first.</p>
    </div>
  )
}
