import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { motion } from 'motion/react'
import {
  AlertCircle,
  BadgeCheck,
  Gauge,
  Info,
  MessageSquareText,
  Sparkles,
  Trophy,
} from 'lucide-react'
import AppHeader from '../components/ui/AppHeader'
import CountUp from '../components/ui/CountUp'
import { dollars, shortDate } from '../lib/glance'
import { fetchPlanMatch } from '../lib/whatIf'
import type { PlanMatch, PlanMatchRow } from '../lib/whatIf'
import type { User } from '../types/auth'

interface PlanMatchmakerProps {
  user: User
  signOut: () => Promise<void>
}

const ease = [0.16, 1, 0.3, 1] as const

function PlanRow({
  row,
  rank,
  best,
  peak,
}: {
  row: PlanMatchRow
  rank: number
  best: boolean
  peak: number
}) {
  const cost = Number(row.you_would_pay)
  const diff = Number(row.difference)
  return (
    <motion.article
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 0.15 + rank * 0.07, duration: 0.5, ease }}
      className={`panel p-5 ${best ? '!border-tide-300/40 ring-1 ring-tide-300/25' : ''}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {best && (
              <span className="chip border-tide-300/40 bg-tide-400/10 text-tide-200">
                <Trophy size={12} aria-hidden="true" />
                Lowest cost for your care
              </span>
            )}
            {row.is_current && (
              <span className="chip border-signal-400/40 bg-signal-400/10 text-signal-300">
                <BadgeCheck size={12} aria-hidden="true" />
                Your plan
              </span>
            )}
          </div>
          <h2 className="mt-2 text-base font-semibold text-ink-50">{row.name}</h2>
          <p className="mt-0.5 text-xs text-ink-400">
            {row.issuer} · {row.metal_level} · {row.plan_type}
            {row.hsa_eligible ? ' · HSA eligible' : ''}
          </p>
        </div>
        <div className="text-right">
          <p className="display text-3xl font-semibold tabular-nums text-ink-50">
            <CountUp value={dollars(row.you_would_pay)} />
          </p>
          <p className="text-[0.7rem] text-ink-400">
            {row.is_current
              ? 'you would pay'
              : diff < 0
                ? `${dollars(Math.abs(diff).toFixed(2))} less than your plan`
                : diff > 0
                  ? `${dollars(diff.toFixed(2))} more than your plan`
                  : 'same as your plan'}
          </p>
        </div>
      </div>

      <div className="mt-4 h-2 overflow-hidden rounded-full bg-abyss-700" aria-hidden="true">
        <motion.div
          className={`h-full rounded-full ${best ? 'bg-tide-400' : row.is_current ? 'bg-signal-400' : 'bg-ink-500'}`}
          initial={{ width: 0 }}
          animate={{ width: `${Math.max((cost / peak) * 100, 2)}%` }}
          transition={{ delay: 0.3 + rank * 0.07, duration: 0.9, ease }}
        />
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
        <div>
          <dt className="text-ink-400">Deductible</dt>
          <dd className="tabular-nums text-ink-100">{dollars(row.deductible)}</dd>
        </div>
        <div>
          <dt className="text-ink-400">Out-of-pocket max</dt>
          <dd className="tabular-nums text-ink-100">{dollars(row.oop_max)}</dd>
        </div>
        <div>
          <dt className="text-ink-400">Plan would pay</dt>
          <dd className="tabular-nums text-kelp-300">{dollars(row.plan_would_pay)}</dd>
        </div>
        <div>
          <dt className="text-ink-400">Claims it wouldn't pay</dt>
          <dd className={`tabular-nums ${row.claims_not_paid ? 'text-ember-300' : 'text-ink-100'}`}>
            {row.claims_not_paid}
          </dd>
        </div>
      </dl>
    </motion.article>
  )
}

export default function PlanMatchmaker({ user, signOut }: PlanMatchmakerProps) {
  const navigate = useNavigate()
  const [match, setMatch] = useState<PlanMatch | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    fetchPlanMatch(controller.signal)
      .then(setMatch)
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return
        const status = (reason as { status?: number }).status
        setError(
          status === 404
            ? 'There are no claims this plan year yet, so there is nothing to compare.'
            : "We couldn't compare plans just now.",
        )
      })
    return () => controller.abort()
  }, [])

  const best = match?.plans.find((p) => p.plan_id === match.best_plan_id)
  const peak = Math.max(...(match?.plans.map((p) => Number(p.you_would_pay)) ?? [1]), 1)

  return (
    <main className="flex min-h-dvh flex-col">
      <AppHeader
        subtitle="Member workspace"
        displayName={user.display_name}
        role={user.role}
        onSignOut={() => void signOut().catch(() => undefined)}
        actions={
          <>
            <button
              type="button"
              onClick={() => navigate('/plan')}
              className="btn-ghost px-3 py-2 text-xs"
            >
              <Gauge size={15} aria-hidden="true" />
              My plan
            </button>
            <button
              type="button"
              onClick={() => navigate('/chat')}
              className="btn-ghost px-3 py-2 text-xs"
            >
              <MessageSquareText size={15} aria-hidden="true" />
              Chat
            </button>
          </>
        }
      />

      <div className="relative z-10 mx-auto w-full max-w-5xl flex-1 px-4 py-8 lg:px-8 lg:py-10">
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.55, ease }}
        >
          <p className="eyebrow !text-tide-300">Plan matchmaker</p>
          <div className="gold-rule mt-3 w-16" />
          <h1 className="display mt-3 text-3xl font-bold text-ink-50 sm:text-4xl">
            Which plan fits <span className="text-tideline">how you use care?</span>
          </h1>
          <p className="mt-2 max-w-2xl text-sm text-ink-300">
            We replayed your claims from this plan year under every plan available to you, using
            each plan's real cost sharing, to see what you would have paid out of pocket.
          </p>
        </motion.div>

        {error && (
          <div
            role="alert"
            className="mt-8 flex items-start gap-2 rounded-xl border border-ember-400/30 bg-ember-500/10 p-4 text-sm text-ember-300"
          >
            <AlertCircle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
            {error}
          </div>
        )}

        {!match && !error && (
          <div role="status" aria-label="Comparing plans" className="mt-8 space-y-3">
            {[0, 1, 2].map((n) => (
              <div key={n} className="skeleton h-36 rounded-[1.25rem]" />
            ))}
          </div>
        )}

        {match && best && (
          <>
            <motion.section
              initial={{ opacity: 0, y: 16 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.08, duration: 0.55, ease }}
              className="mt-8 overflow-hidden rounded-[1.25rem] border border-tide-300/25 bg-gradient-to-br from-tide-400/[0.1] to-transparent p-5"
              aria-label="Summary"
            >
              <p className="flex items-start gap-2.5 text-ink-50">
                <Sparkles size={18} className="mt-1 shrink-0 text-tide-300" aria-hidden="true" />
                {match.current_is_best ? (
                  <span className="display text-xl font-semibold">
                    Your current plan was already the lowest-cost choice for your care this year.
                  </span>
                ) : (
                  <span className="display text-xl font-semibold">
                    {best.name} would have saved you{' '}
                    <span className="text-tideline">{dollars(match.saving)}</span> this year.
                  </span>
                )}
              </p>
              <p className="mt-2 pl-7 text-xs text-ink-400">
                {match.claims_compared} claims from {shortDate(match.first_service)} to{' '}
                {shortDate(match.last_service)}, compared across {match.plans.length} plans for{' '}
                {match.plan_year}.
              </p>
            </motion.section>

            <div className="mt-4 space-y-3">
              {match.plans.map((row, rank) => (
                <PlanRow
                  key={row.plan_id}
                  row={row}
                  rank={rank}
                  best={row.plan_id === match.best_plan_id}
                  peak={peak}
                />
              ))}
            </div>

            <ul className="mt-6 space-y-1.5 text-[0.72rem] leading-relaxed text-ink-500">
              {match.notes.map((note) => (
                <li key={note} className="flex gap-1.5">
                  <Info size={12} className="mt-0.5 shrink-0" aria-hidden="true" />
                  {note}
                </li>
              ))}
              <li className="flex gap-1.5">
                <Info size={12} className="mt-0.5 shrink-0" aria-hidden="true" />
                Plan designs are public CMS Marketplace data; your claims are synthetic demo data.
                No AI model is used on this page.
              </li>
            </ul>
          </>
        )}
      </div>
    </main>
  )
}
