import { motion } from 'motion/react'
import { Pill } from 'lucide-react'

export interface RefillResult {
  drug_name: string
  last_fill: string
  next_due: string
  days_until_due: number
  status: 'overdue' | 'due_today' | 'due_soon' | 'upcoming'
}

interface Props {
  refills: RefillResult[]
}

const TONE: Record<RefillResult['status'], { chip: string; bar: string }> = {
  overdue: { chip: 'border-ember-400/40 bg-ember-500/10 text-ember-300', bar: 'bg-ember-400' },
  due_today: {
    chip: 'border-signal-400/40 bg-signal-400/10 text-signal-300',
    bar: 'bg-signal-400',
  },
  due_soon: { chip: 'border-signal-400/40 bg-signal-400/10 text-signal-300', bar: 'bg-signal-400' },
  upcoming: { chip: 'border-kelp-400/35 bg-kelp-500/10 text-kelp-300', bar: 'bg-kelp-400' },
}

/** How close the next refill is, as a 0–1 urgency for the countdown bar. */
function urgency(days: number): number {
  if (days <= 0) return 1
  return Math.max(0.06, 1 - days / 30)
}

export default function RefillCards({ refills }: Props) {
  return (
    <section className="mt-4 space-y-3">
      <h3 className="eyebrow !text-[0.62rem]">Medication refill schedule</h3>

      {refills.length === 0 && <p className="text-sm text-ink-400">No refill schedules found.</p>}

      <div className="grid gap-2.5 sm:grid-cols-2">
        {refills.map((refill, index) => {
          const tone = TONE[refill.status] ?? TONE.upcoming
          return (
            <motion.article
              key={`${refill.drug_name}-${index}`}
              initial={{ opacity: 0, y: 14 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.1 + index * 0.07, duration: 0.45 }}
              className="panel p-4"
            >
              <div className="flex items-center gap-2.5">
                <span className="flex size-8 items-center justify-center rounded-lg bg-white/[0.05] text-tide-300">
                  <Pill size={15} aria-hidden="true" />
                </span>
                <h4 className="text-sm font-semibold text-ink-50">{refill.drug_name}</h4>
              </div>

              <dl className="mt-3 grid grid-cols-2 gap-2 text-xs">
                <div>
                  <dt className="text-ink-400">Last filled</dt>
                  <dd className="font-mono text-ink-100">{refill.last_fill}</dd>
                </div>
                <div>
                  <dt className="text-ink-400">Next refill</dt>
                  <dd className="font-mono text-ink-100">{refill.next_due}</dd>
                </div>
              </dl>

              <div
                className="mt-3 h-1 overflow-hidden rounded-full bg-white/[0.06]"
                aria-hidden="true"
              >
                <motion.div
                  className={`h-full rounded-full ${tone.bar}`}
                  initial={{ width: 0 }}
                  animate={{ width: `${urgency(refill.days_until_due) * 100}%` }}
                  transition={{ delay: 0.3 + index * 0.07, duration: 0.9, ease: [0.16, 1, 0.3, 1] }}
                />
              </div>

              <span className={`chip mt-3 ${tone.chip}`}>
                {refill.days_until_due < 0
                  ? `Overdue by ${Math.abs(refill.days_until_due)} days`
                  : refill.days_until_due === 0
                    ? 'Due today'
                    : `Due in ${refill.days_until_due} days`}
              </span>
            </motion.article>
          )
        })}
      </div>

      <p className="text-xs text-ink-400">
        Synthetic refill schedules, not dosing instructions. Confirm refill availability with your
        pharmacy.
      </p>
    </section>
  )
}
