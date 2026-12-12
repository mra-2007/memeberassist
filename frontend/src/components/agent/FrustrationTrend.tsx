import { motion } from 'motion/react'
import type { HandoffSentiment, Mood } from '../../types/agent'

interface FrustrationTrendProps {
  sentiment?: HandoffSentiment | undefined
  maxFrustration: number
}

const MOOD_STYLE: Record<Mood, { label: string; badge: string; bar: string }> = {
  calm: {
    label: 'Calm',
    badge: 'border-kelp-400/35 bg-kelp-500/10 text-kelp-300',
    bar: 'bg-gradient-to-t from-kelp-500/50 to-kelp-400',
  },
  tense: {
    label: 'Tense',
    badge: 'border-signal-400/35 bg-signal-400/10 text-signal-300',
    bar: 'bg-gradient-to-t from-signal-500/50 to-signal-400',
  },
  frustrated: {
    label: 'Frustrated',
    badge: 'border-ember-400/35 bg-ember-500/10 text-ember-300',
    bar: 'bg-gradient-to-t from-ember-500/50 to-ember-400',
  },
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
      <p className="mt-3 text-xs text-ink-400">
        Maximum frustration score: {maxFrustration.toFixed(2)}
      </p>
    )
  }

  const style = MOOD_STYLE[sentiment.mood] ?? MOOD_STYLE.calm
  const barThreshold = 0.6

  return (
    <div className="mt-4 border-t border-white/[0.06] pt-4">
      <div className="flex flex-wrap items-center gap-3 text-xs text-ink-300">
        <span className={`chip ${style.badge}`}>Mood: {style.label}</span>
        <span>Rolling frustration {sentiment.rolling_frustration.toFixed(2)}</span>
        <span>Peak {maxFrustration.toFixed(2)}</span>
      </div>

      {sentiment.trend.length > 0 ? (
        <div
          className="mt-3 flex h-16 items-end gap-1 border-b border-white/[0.08]"
          role="img"
          aria-label={`Frustration per member message: ${sentiment.trend
            .map((score) => score.toFixed(2))
            .join(', ')}`}
        >
          {sentiment.trend.map((score, index) => (
            <motion.div
              key={index}
              title={`Message ${index + 1}: ${score.toFixed(2)}`}
              className={`w-3 min-h-[3px] rounded-t-[4px] ${MOOD_STYLE[moodOf(score, barThreshold)].bar}`}
              initial={{ height: '0%' }}
              animate={{ height: `${Math.max(5, Math.round(score * 100))}%` }}
              transition={{ delay: 0.15 + index * 0.05, duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
            />
          ))}
        </div>
      ) : (
        <p className="mt-2 text-xs text-ink-400">No messages were scored by the emotion model.</p>
      )}
      <p className="mt-1.5 text-[11px] text-ink-500">One bar per member message, oldest first.</p>
    </div>
  )
}
