import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import {
  AlertCircle,
  BadgeCheck,
  Calculator,
  Gauge,
  MessageSquareText,
  RotateCcw,
  ShieldCheck,
  Wallet,
} from 'lucide-react'
import AppHeader from '../components/ui/AppHeader'
import { dollars } from '../lib/glance'
import { fetchWhatIf, fetchWhatIfServices } from '../lib/whatIf'
import type { WhatIfResult, WhatIfService } from '../lib/whatIf'
import type { User } from '../types/auth'

interface CostWhatIfProps {
  user: User
  signOut: () => Promise<void>
}

const ease = [0.16, 1, 0.3, 1] as const
const DEFAULT_CODE = '73721'

/** A price slider range that always includes the benchmark with room either side. */
function priceMax(benchmark: number): number {
  const top = Math.max(benchmark * 3, 200)
  const step = top > 2000 ? 100 : top > 500 ? 25 : 5
  return Math.ceil(top / step) * step
}

function Bars({ result }: { result: WhatIfResult }) {
  const peak = Math.max(...result.series.map((v) => Number(v.you_pay)), 1)
  return (
    <div
      className="flex h-44 items-end gap-1.5"
      role="img"
      aria-label={`What you pay for each of ${result.visits} visits`}
    >
      {result.series.map((v) => {
        const total = Number(v.you_pay)
        const ded = Number(v.to_deductible)
        const share = Math.max(total - ded, 0)
        const capped = result.oop_reached_at_visit !== null && v.visit > result.oop_reached_at_visit
        return (
          <div
            key={v.visit}
            className="group relative flex h-full min-w-0 flex-1 flex-col justify-end"
          >
            <span className="pointer-events-none absolute -top-7 left-1/2 z-10 -translate-x-1/2 whitespace-nowrap rounded-md bg-ink-50 px-1.5 py-0.5 text-[0.65rem] font-semibold text-abyss-950 opacity-0 transition group-hover:opacity-100">
              {dollars(v.you_pay)}
            </span>
            <motion.div
              layout
              className="flex w-full flex-col justify-end overflow-hidden rounded-t-md"
              initial={false}
              animate={{ height: `${Math.max((total / peak) * 100, capped ? 2 : 3)}%` }}
              transition={{ duration: 0.5, ease }}
            >
              {share > 0 && (
                <div className="w-full bg-signal-400" style={{ flexGrow: share, minHeight: 2 }} />
              )}
              {ded > 0 && (
                <div className="w-full bg-tide-400" style={{ flexGrow: ded, minHeight: 2 }} />
              )}
              {total === 0 && <div className="h-full w-full bg-kelp-400/50" />}
            </motion.div>
            <span className="mt-1 text-center text-[0.6rem] tabular-nums text-ink-500">
              {v.visit}
            </span>
          </div>
        )
      })}
    </div>
  )
}

export default function CostWhatIf({ user, signOut }: CostWhatIfProps) {
  const navigate = useNavigate()
  const [services, setServices] = useState<WhatIfService[] | null>(null)
  const [maxVisits, setMaxVisits] = useState(24)
  const [code, setCode] = useState<string>('')
  const [visits, setVisits] = useState(6)
  const [price, setPrice] = useState<number | null>(null)
  const [result, setResult] = useState<WhatIfResult | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    fetchWhatIfServices(controller.signal)
      .then((list) => {
        setServices(list.services)
        setMaxVisits(list.max_visits)
        const preferred = list.services.find((s) => s.code === DEFAULT_CODE) ?? list.services[0]
        if (preferred) setCode(preferred.code)
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("We couldn't load the list of services.")
      })
    return () => controller.abort()
  }, [])

  useEffect(() => {
    if (!code) return
    const controller = new AbortController()
    const timer = window.setTimeout(() => {
      fetchWhatIf(code, visits, price, controller.signal)
        .then((next) => {
          setResult(next)
          setError(null)
        })
        .catch(() => {
          if (!controller.signal.aborted) setError("We couldn't work out that estimate.")
        })
    }, 180)
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [code, visits, price])

  const service = useMemo(() => services?.find((s) => s.code === code) ?? null, [services, code])
  const benchmark = Number(service?.benchmark ?? 0)
  const shownPrice = price ?? benchmark
  const top = priceMax(benchmark)
  const step = top > 2000 ? 25 : top > 500 ? 5 : 1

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

      <div className="relative z-10 mx-auto w-full max-w-6xl flex-1 px-4 py-8 lg:px-8 lg:py-10">
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.55, ease }}
        >
          <p className="eyebrow !text-tide-300">Cost what-if</p>
          <div className="gold-rule mt-3 w-16" />
          <h1 className="display mt-3 text-3xl font-bold text-ink-50 sm:text-4xl">
            What would it <span className="text-tideline">cost me?</span>
          </h1>
          <p className="mt-2 max-w-2xl text-sm text-ink-300">
            Pick a service, slide the number of visits and the price. Every visit is worked out with
            your plan's real cost sharing and your remaining deductible, so you can see when the
            deductible is met and when your out-of-pocket limit stops the bills.
          </p>
        </motion.div>

        <div className="mt-8 grid gap-4 lg:grid-cols-[0.9fr_1.1fr]">
          <motion.section
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.08, duration: 0.55, ease }}
            className="panel space-y-6 p-5"
            aria-label="Your scenario"
          >
            <div>
              <label htmlFor="whatif-service" className="eyebrow">
                Service
              </label>
              <select
                id="whatif-service"
                value={code}
                disabled={!services}
                onChange={(event) => {
                  setCode(event.target.value)
                  setPrice(null)
                }}
                className="field mt-2 w-full px-3 py-2.5 text-sm"
              >
                {(services ?? []).map((s) => (
                  <option key={s.code} value={s.code}>
                    {s.name}
                  </option>
                ))}
              </select>
              {result && (
                <p className="mt-2 flex items-start gap-1.5 text-xs text-ink-400">
                  <BadgeCheck
                    size={13}
                    className="mt-px shrink-0 text-tide-300"
                    aria-hidden="true"
                  />
                  <span>
                    Your plan, in network: <span className="text-ink-100">{result.rule.text}</span>
                  </span>
                </p>
              )}
            </div>

            <div>
              <div className="flex items-baseline justify-between">
                <label htmlFor="whatif-visits" className="eyebrow">
                  Number of visits
                </label>
                <span className="display text-3xl font-semibold tabular-nums text-ink-50">
                  {visits}
                </span>
              </div>
              <input
                id="whatif-visits"
                type="range"
                min={1}
                max={maxVisits}
                value={visits}
                onChange={(event) => setVisits(Number(event.target.value))}
                className="mt-3 w-full cursor-pointer accent-tide-400"
              />
              <div className="mt-1 flex justify-between text-[0.65rem] text-ink-500">
                <span>1</span>
                <span>{maxVisits}</span>
              </div>
            </div>

            <div>
              <div className="flex items-baseline justify-between">
                <label htmlFor="whatif-price" className="eyebrow">
                  Price per visit
                </label>
                <span className="display text-3xl font-semibold tabular-nums text-ink-50">
                  {dollars(shownPrice.toFixed(2))}
                </span>
              </div>
              <input
                id="whatif-price"
                type="range"
                min={0}
                max={top}
                step={step}
                value={shownPrice}
                disabled={!service}
                onChange={(event) => setPrice(Number(event.target.value))}
                className="mt-3 w-full cursor-pointer accent-tide-400"
              />
              <div className="mt-1 flex items-center justify-between gap-2 text-xs text-ink-400">
                <span>
                  {price === null
                    ? 'Medicare benchmark price'
                    : `Your price (benchmark ${dollars(benchmark.toFixed(2))})`}
                </span>
                {price !== null && (
                  <button
                    type="button"
                    onClick={() => setPrice(null)}
                    className="btn-ghost px-2.5 py-1 text-[0.7rem]"
                  >
                    <RotateCcw size={12} aria-hidden="true" />
                    Use benchmark
                  </button>
                )}
              </div>
            </div>

            {result && (
              <dl className="grid grid-cols-2 gap-2 text-xs">
                <div className="rounded-lg border border-white/[0.06] bg-abyss-950/50 px-2.5 py-2">
                  <dt className="text-ink-400">Deductible left now</dt>
                  <dd className="mt-0.5 font-semibold tabular-nums text-ink-100">
                    {dollars(result.start.deductible_left)}
                  </dd>
                </div>
                <div className="rounded-lg border border-white/[0.06] bg-abyss-950/50 px-2.5 py-2">
                  <dt className="text-ink-400">Out-of-pocket left now</dt>
                  <dd className="mt-0.5 font-semibold tabular-nums text-ink-100">
                    {dollars(result.start.oop_left)}
                  </dd>
                </div>
              </dl>
            )}
          </motion.section>

          <motion.section
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.14, duration: 0.55, ease }}
            className="panel p-5"
            aria-label="Your estimate"
            aria-live="polite"
          >
            {error && (
              <div
                role="alert"
                className="mb-4 flex items-start gap-2 rounded-xl border border-ember-400/30 bg-ember-500/10 p-3 text-sm text-ember-300"
              >
                <AlertCircle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
                {error}
              </div>
            )}

            {!result && !error && <div className="skeleton h-80 rounded-xl" />}

            {result && (
              <>
                <div className="grid gap-3 sm:grid-cols-3">
                  <div className="sm:col-span-1">
                    <p className="eyebrow flex items-center gap-1.5">
                      <Wallet size={12} aria-hidden="true" />
                      You'd pay
                    </p>
                    <AnimatePresence mode="popLayout" initial={false}>
                      <motion.p
                        key={result.total.you_pay}
                        initial={{ opacity: 0, y: 8 }}
                        animate={{ opacity: 1, y: 0 }}
                        exit={{ opacity: 0, y: -8 }}
                        transition={{ duration: 0.25 }}
                        className="display mt-1 text-4xl font-semibold tabular-nums text-ink-50"
                      >
                        {dollars(result.total.you_pay)}
                      </motion.p>
                    </AnimatePresence>
                  </div>
                  <div>
                    <p className="eyebrow">Your plan pays</p>
                    <p className="display mt-1 text-2xl font-semibold tabular-nums text-kelp-300">
                      {dollars(result.total.plan_pays)}
                    </p>
                  </div>
                  <div>
                    <p className="eyebrow">Total cost</p>
                    <p className="display mt-1 text-2xl font-semibold tabular-nums text-ink-200">
                      {dollars(result.total.cost)}
                    </p>
                  </div>
                </div>

                <div className="mt-4 flex flex-wrap gap-2">
                  {result.deductible_met_at_visit !== null && (
                    <span className="chip border-tide-300/30 bg-tide-400/10 text-tide-200">
                      <Calculator size={12} aria-hidden="true" />
                      Deductible met on visit {result.deductible_met_at_visit}
                    </span>
                  )}
                  {result.oop_reached_at_visit !== null && (
                    <span className="chip border-kelp-400/35 bg-kelp-500/10 text-kelp-300">
                      <ShieldCheck size={12} aria-hidden="true" />
                      Out-of-pocket limit reached on visit {result.oop_reached_at_visit}: every
                      visit after is $0
                    </span>
                  )}
                  {!result.rule.covered && (
                    <span className="chip border-ember-400/40 bg-ember-500/10 text-ember-300">
                      Not covered: the full price is yours and doesn't count toward your limits
                    </span>
                  )}
                </div>

                <div className="mt-8">
                  <Bars result={result} />
                  <div className="mt-3 flex flex-wrap gap-4 text-[0.7rem] text-ink-400">
                    <span className="flex items-center gap-1.5">
                      <span className="size-2.5 rounded-sm bg-tide-400" /> Goes to your deductible
                    </span>
                    <span className="flex items-center gap-1.5">
                      <span className="size-2.5 rounded-sm bg-signal-400" /> Copay or coinsurance
                    </span>
                    <span className="flex items-center gap-1.5">
                      <span className="size-2.5 rounded-sm bg-kelp-400/50" /> $0 to you
                    </span>
                  </div>
                </div>

                <p className="mt-6 text-[0.7rem] leading-relaxed text-ink-500">
                  {result.disclaimer} Price basis: {result.service.price_basis}. No AI model is used
                  for this estimate.
                </p>
              </>
            )}
          </motion.section>
        </div>
      </div>
    </main>
  )
}
