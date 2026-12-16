import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { motion } from 'motion/react'
import {
  AlertCircle,
  ArrowRight,
  BadgeCheck,
  CalendarClock,
  Calculator,
  ClipboardCheck,
  FileWarning,
  MessageSquareText,
  Pill,
  Receipt,
  RefreshCw,
  ShieldCheck,
  Trophy,
  Wallet,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import AppHeader from '../components/ui/AppHeader'
import CountUp from '../components/ui/CountUp'
import { trackSpotlight } from '../components/ui/spotlight'
import { dollars, fetchGlance, shortDate } from '../lib/glance'
import type {
  GlanceAppeal,
  GlanceMeter,
  GlancePriorAuth,
  GlanceRefill,
  GlanceStep,
  PlanGlance as Glance,
} from '../types/glance'
import type { User } from '../types/auth'

interface PlanGlanceProps {
  user: User
  signOut: () => Promise<void>
}

const ease = [0.16, 1, 0.3, 1] as const

const rise = (delay: number) => ({
  initial: { opacity: 0, y: 16 },
  animate: { opacity: 1, y: 0 },
  transition: { delay, duration: 0.55, ease },
})

/* ------------------------------------------------------------------------- */
/* progress ring                                                              */
/* ------------------------------------------------------------------------- */
function Ring({ percent, tone, label }: { percent: number; tone: string; label: string }) {
  const r = 52
  const c = 2 * Math.PI * r
  const shown = Math.min(Math.max(percent, 0), 100)
  return (
    <div className="relative size-36 shrink-0">
      <svg viewBox="0 0 120 120" className="size-full -rotate-90" aria-hidden="true">
        <circle cx="60" cy="60" r={r} fill="none" strokeWidth="10" className="stroke-abyss-700" />
        <motion.circle
          cx="60"
          cy="60"
          r={r}
          fill="none"
          strokeWidth="10"
          strokeLinecap="round"
          className={tone}
          strokeDasharray={c}
          initial={{ strokeDashoffset: c }}
          animate={{ strokeDashoffset: c * (1 - shown / 100) }}
          transition={{ delay: 0.25, duration: 1.3, ease }}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <CountUp
          value={`${Math.round(shown)}%`}
          className="display text-3xl font-semibold text-ink-50"
        />
        <span className="text-[0.68rem] text-ink-400">{label}</span>
      </div>
    </div>
  )
}

function MeterCard({
  title,
  icon: Icon,
  meter,
  tone,
  delay,
}: {
  title: string
  icon: LucideIcon
  meter: GlanceMeter
  tone: string
  delay: number
}) {
  return (
    <motion.section
      {...rise(delay)}
      onPointerMove={trackSpotlight}
      className="panel spotlight flex flex-col gap-5 p-5 sm:flex-row sm:items-center"
      aria-label={title}
    >
      <Ring percent={meter.percent} tone={tone} label="used" />
      <div className="min-w-0 flex-1">
        <p className="eyebrow flex items-center gap-2">
          <Icon size={13} aria-hidden="true" />
          {title}
        </p>
        {meter.met ? (
          <p className="display mt-2 text-2xl font-semibold text-kelp-300">Met for the year</p>
        ) : (
          <p className="display mt-2 text-2xl font-semibold text-ink-50">
            <CountUp value={dollars(meter.left)} /> <span className="text-base">left</span>
          </p>
        )}
        <dl className="mt-3 grid grid-cols-2 gap-2 text-xs">
          <div className="rounded-lg border border-white/[0.06] bg-abyss-950/50 px-2.5 py-2">
            <dt className="text-ink-400">Used</dt>
            <dd className="mt-0.5 font-semibold tabular-nums text-ink-100">
              {dollars(meter.used)}
            </dd>
          </div>
          <div className="rounded-lg border border-white/[0.06] bg-abyss-950/50 px-2.5 py-2">
            <dt className="text-ink-400">Plan limit</dt>
            <dd className="mt-0.5 font-semibold tabular-nums text-ink-100">
              {dollars(meter.limit)}
            </dd>
          </div>
        </dl>
      </div>
    </motion.section>
  )
}

/* ------------------------------------------------------------------------- */
/* small building blocks                                                      */
/* ------------------------------------------------------------------------- */
function Card({
  title,
  icon: Icon,
  count,
  delay,
  children,
}: {
  title: string
  icon: LucideIcon
  count: number
  delay: number
  children: ReactNode
}) {
  return (
    <motion.section {...rise(delay)} className="panel flex flex-col p-5" aria-label={title}>
      <header className="flex items-center justify-between gap-3">
        <h2 className="flex items-center gap-2.5 text-sm font-semibold text-ink-50">
          <span className="flex size-8 items-center justify-center rounded-lg border border-tide-300/20 bg-tide-400/10 text-tide-300">
            <Icon size={15} aria-hidden="true" />
          </span>
          {title}
        </h2>
        <span className="chip border-white/10 bg-white/[0.04] text-ink-300">{count}</span>
      </header>
      <div className="mt-4 flex-1 space-y-3">{children}</div>
    </motion.section>
  )
}

function Empty({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-xl border border-dashed border-white/10 px-3 py-4 text-center text-xs text-ink-400">
      {children}
    </p>
  )
}

function Bar({ fraction, tone, delay }: { fraction: number; tone: string; delay: number }) {
  return (
    <div className="h-1.5 overflow-hidden rounded-full bg-abyss-700" aria-hidden="true">
      <motion.div
        className={`h-full rounded-full ${tone}`}
        initial={{ width: 0 }}
        animate={{ width: `${Math.min(Math.max(fraction, 0.04), 1) * 100}%` }}
        transition={{ delay, duration: 0.9, ease }}
      />
    </div>
  )
}

function AskButton({
  ask,
  onAsk,
  label,
}: {
  ask: string
  onAsk: (q: string) => void
  label: string
}) {
  return (
    <button
      type="button"
      onClick={() => onAsk(ask)}
      className="btn-ghost mt-1 px-2.5 py-1.5 text-[0.72rem]"
    >
      <MessageSquareText size={13} aria-hidden="true" />
      {label}
    </button>
  )
}

/* ------------------------------------------------------------------------- */
/* cards                                                                      */
/* ------------------------------------------------------------------------- */
function PriorAuthItem({ pa, onAsk }: { pa: GlancePriorAuth; onAsk: (q: string) => void }) {
  const needsInfo = pa.status === 'NEEDS_INFO' || pa.missing_items.length > 0
  return (
    <article className="rounded-xl border border-white/[0.06] bg-abyss-950/40 p-3">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="font-mono text-[0.7rem] text-ink-400">{pa.pa_id}</p>
          <p className="mt-0.5 text-sm font-medium text-ink-50">{pa.procedure}</p>
        </div>
        <span
          className={`chip shrink-0 ${
            needsInfo
              ? 'border-signal-400/40 bg-signal-400/10 text-signal-300'
              : 'border-kelp-400/35 bg-kelp-500/10 text-kelp-300'
          }`}
        >
          {pa.status === 'NEEDS_INFO' ? 'Needs info' : 'In review'}
        </span>
      </div>
      {pa.days_waiting !== null && (
        <p className="mt-2 text-xs text-ink-400">
          Submitted {pa.submitted ? shortDate(pa.submitted) : ''} · waiting {pa.days_waiting}{' '}
          {pa.days_waiting === 1 ? 'day' : 'days'}
        </p>
      )}
      {pa.missing_items.length > 0 && (
        <ul className="mt-2 space-y-1 text-xs text-signal-300">
          {pa.missing_items.map((item) => (
            <li key={item} className="flex gap-1.5">
              <FileWarning size={13} className="mt-px shrink-0" aria-hidden="true" />
              {item}
            </li>
          ))}
        </ul>
      )}
      <AskButton
        ask={`What is the status of prior authorization ${pa.pa_id}?`}
        onAsk={onAsk}
        label="Ask about it"
      />
    </article>
  )
}

function AppealItem({
  appeal,
  index,
  onAsk,
}: {
  appeal: GlanceAppeal
  index: number
  onAsk: (q: string) => void
}) {
  return (
    <article
      className={`rounded-xl border p-3 ${
        appeal.urgent
          ? 'border-ember-400/35 bg-ember-500/[0.06]'
          : 'border-white/[0.06] bg-abyss-950/40'
      }`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-mono text-[0.7rem] text-ink-400">{appeal.claim_id}</p>
          <p className="mt-0.5 text-sm font-medium text-ink-50">{appeal.procedure}</p>
          <p className="mt-0.5 text-xs text-ink-400">{appeal.denial_label}</p>
        </div>
        <div className="shrink-0 text-right">
          <p
            className={`display text-2xl font-semibold leading-none ${
              appeal.urgent ? 'text-ember-300' : 'text-ink-50'
            }`}
          >
            <CountUp value={appeal.days_left} />
          </p>
          <p className="mt-1 text-[0.68rem] text-ink-400">days left</p>
        </div>
      </div>
      <div className="mt-3">
        <Bar
          fraction={appeal.days_left / appeal.window_days}
          tone={appeal.urgent ? 'bg-ember-400' : 'bg-tide-400'}
          delay={0.35 + index * 0.08}
        />
      </div>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-ink-400">
        <span>File by {shortDate(appeal.deadline)}</span>
        {appeal.letter_drafted && (
          <span className="chip border-kelp-400/35 bg-kelp-500/10 text-kelp-300">
            <BadgeCheck size={12} aria-hidden="true" />
            Letter drafted
          </span>
        )}
      </div>
      {!appeal.letter_drafted && (
        <AskButton
          ask={`Draft an appeal letter for claim ${appeal.claim_id}.`}
          onAsk={onAsk}
          label="Draft my appeal letter"
        />
      )}
    </article>
  )
}

const REFILL_TONE: Record<GlanceRefill['status'], { chip: string; bar: string; label: string }> = {
  overdue: {
    chip: 'border-ember-400/40 bg-ember-500/10 text-ember-300',
    bar: 'bg-ember-400',
    label: 'Overdue',
  },
  due_today: {
    chip: 'border-signal-400/40 bg-signal-400/10 text-signal-300',
    bar: 'bg-signal-400',
    label: 'Due today',
  },
  due_soon: {
    chip: 'border-signal-400/40 bg-signal-400/10 text-signal-300',
    bar: 'bg-signal-400',
    label: 'Due soon',
  },
  upcoming: {
    chip: 'border-kelp-400/35 bg-kelp-500/10 text-kelp-300',
    bar: 'bg-kelp-400',
    label: 'Upcoming',
  },
}

function RefillItem({ refill, index }: { refill: GlanceRefill; index: number }) {
  const tone = REFILL_TONE[refill.status]
  const days = refill.days_until_due
  return (
    <article className="rounded-xl border border-white/[0.06] bg-abyss-950/40 p-3">
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm font-medium text-ink-50">{refill.drug_name}</p>
        <span className={`chip shrink-0 ${tone.chip}`}>{tone.label}</span>
      </div>
      <p className="mt-1 text-xs text-ink-400">
        {days < 0
          ? `Was due ${shortDate(refill.next_due)}, ${Math.abs(days)} ${days === -1 ? 'day' : 'days'} ago`
          : days === 0
            ? 'Due today'
            : `Due ${shortDate(refill.next_due)}, in ${days} ${days === 1 ? 'day' : 'days'}`}
      </p>
      <div className="mt-2.5">
        <Bar
          fraction={days <= 0 ? 1 : 1 - days / Math.max(refill.days_supply, 1)}
          tone={tone.bar}
          delay={0.45 + index * 0.08}
        />
      </div>
    </article>
  )
}

const STEP_ICON: Record<GlanceStep['kind'], LucideIcon> = {
  appeal: FileWarning,
  prior_authorization: ClipboardCheck,
  refill: Pill,
  deductible: Wallet,
}

/* ------------------------------------------------------------------------- */
/* page                                                                       */
/* ------------------------------------------------------------------------- */
export default function PlanGlance({ user, signOut }: PlanGlanceProps) {
  const navigate = useNavigate()
  const [glance, setGlance] = useState<Glance | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    fetchGlance(controller.signal)
      .then((result) => {
        setGlance(result)
        setFailed(false)
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          console.warn('plan glance failed', error)
          setFailed(true)
        }
      })
    return () => controller.abort()
  }, [attempt])

  const ask = (question: string) => navigate('/chat', { state: { ask: question } })
  const firstName = user.display_name.split(/\s+/)[0] ?? user.display_name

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
              onClick={() => navigate('/what-if')}
              className="btn-ghost px-3 py-2 text-xs"
            >
              <Calculator size={15} aria-hidden="true" />
              Cost what-if
            </button>
            <button
              type="button"
              onClick={() => navigate('/chat')}
              className="btn-ghost px-3 py-2 text-xs"
            >
              <MessageSquareText size={15} aria-hidden="true" />
              Back to chat
            </button>
          </>
        }
      />

      <div className="relative z-10 mx-auto w-full max-w-6xl flex-1 px-4 py-8 lg:px-8 lg:py-10">
        {failed && (
          <div
            role="alert"
            className="mx-auto flex max-w-lg items-start gap-3 rounded-2xl border border-ember-400/30 bg-ember-500/10 p-4 text-sm text-ember-300"
          >
            <AlertCircle size={18} className="mt-0.5 shrink-0" aria-hidden="true" />
            <div className="flex-1">
              <p>We couldn't load your plan summary just now.</p>
              <button
                type="button"
                onClick={() => setAttempt((n) => n + 1)}
                className="btn-ghost mt-3 px-3 py-1.5 text-xs"
              >
                <RefreshCw size={13} aria-hidden="true" />
                Try again
              </button>
            </div>
          </div>
        )}

        {!glance && !failed && (
          <div role="status" className="grid gap-4 md:grid-cols-2" aria-label="Loading your plan">
            {[0, 1, 2, 3].map((n) => (
              <div key={n} className="skeleton h-44 rounded-[1.25rem]" />
            ))}
          </div>
        )}

        {glance && (
          <>
            <motion.div {...rise(0)}>
              <p className="eyebrow !text-tide-300">
                Plan year {glance.plan.year} · as of {shortDate(glance.as_of)}
              </p>
              <div className="gold-rule mt-3 w-16" />
              <h1 className="display mt-3 text-3xl font-bold text-ink-50 sm:text-4xl">
                Your plan at a <span className="text-tideline">glance</span>, {firstName}
              </h1>
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
                <span className="chip border-tide-300/30 bg-tide-400/10 text-tide-200">
                  <BadgeCheck size={12} aria-hidden="true" />
                  {glance.plan.name}
                </span>
                <span className="chip border-white/10 bg-white/[0.04] text-ink-300">
                  {glance.plan.metal_level} · {glance.plan.plan_type}
                </span>
                <span className="chip border-white/10 bg-white/[0.04] text-ink-300">
                  {glance.plan.issuer}
                </span>
                {glance.plan.hsa_eligible && (
                  <span className="chip border-kelp-400/35 bg-kelp-500/10 text-kelp-300">
                    HSA eligible
                  </span>
                )}
              </div>
            </motion.div>

            <div className="mt-8 grid gap-4 lg:grid-cols-[1fr_1fr_0.85fr]">
              {glance.balances.available &&
              glance.balances.deductible &&
              glance.balances.out_of_pocket ? (
                <>
                  <MeterCard
                    title="Deductible"
                    icon={Wallet}
                    meter={glance.balances.deductible}
                    tone="stroke-tide-400"
                    delay={0.08}
                  />
                  <MeterCard
                    title="Out-of-pocket maximum"
                    icon={ShieldCheck}
                    meter={glance.balances.out_of_pocket}
                    tone="stroke-signal-400"
                    delay={0.14}
                  />
                </>
              ) : (
                <motion.div
                  {...rise(0.08)}
                  className="panel p-5 text-sm text-ink-300 lg:col-span-2"
                >
                  Your deductible and out-of-pocket balances for this plan year aren't on file yet.
                </motion.div>
              )}

              <motion.section {...rise(0.2)} className="panel p-5" aria-label="This year so far">
                <p className="eyebrow flex items-center gap-2">
                  <Receipt size={13} aria-hidden="true" />
                  This year so far
                </p>
                <p className="display mt-2 text-2xl font-semibold text-ink-50">
                  <CountUp value={dollars(glance.year_to_date.you_owe)} />
                </p>
                <p className="text-xs text-ink-400">
                  your share of {glance.year_to_date.claims} claims
                </p>
                <dl className="mt-4 space-y-2 text-xs">
                  <div className="flex justify-between gap-2">
                    <dt className="text-ink-400">Your plan paid</dt>
                    <dd className="font-semibold tabular-nums text-kelp-300">
                      {dollars(glance.year_to_date.plan_paid)}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-ink-400">Billed by providers</dt>
                    <dd className="tabular-nums text-ink-100">
                      {dollars(glance.year_to_date.billed)}
                    </dd>
                  </div>
                </dl>
                <div className="mt-4 flex flex-wrap gap-1.5">
                  <span className="chip border-kelp-400/35 bg-kelp-500/10 text-kelp-300">
                    {glance.year_to_date.paid} paid
                  </span>
                  <span className="chip border-signal-400/40 bg-signal-400/10 text-signal-300">
                    {glance.year_to_date.pending} pending
                  </span>
                  <span className="chip border-ember-400/40 bg-ember-500/10 text-ember-300">
                    {glance.year_to_date.denied} denied
                  </span>
                </div>
              </motion.section>
            </div>

            <motion.button
              {...rise(0.24)}
              type="button"
              onClick={() => navigate('/what-if')}
              className="panel interactive group mt-4 flex w-full items-center gap-3 p-4 text-left"
            >
              <span className="flex size-9 shrink-0 items-center justify-center rounded-xl border border-signal-400/30 bg-signal-400/10 text-signal-300">
                <Calculator size={16} aria-hidden="true" />
              </span>
              <span className="flex-1">
                <span className="block text-sm font-semibold text-ink-50">
                  Planning more care this year?
                </span>
                <span className="block text-xs text-ink-400">
                  Slide the number of visits and see what you'd pay under your plan.
                </span>
              </span>
              <ArrowRight
                size={15}
                aria-hidden="true"
                className="shrink-0 text-tide-300 transition group-hover:translate-x-0.5"
              />
            </motion.button>

            <motion.button
              {...rise(0.25)}
              type="button"
              onClick={() => navigate('/plan-match')}
              className="panel interactive group mt-3 flex w-full items-center gap-3 p-4 text-left"
            >
              <span className="flex size-9 shrink-0 items-center justify-center rounded-xl border border-tide-300/25 bg-tide-400/10 text-tide-300">
                <Trophy size={16} aria-hidden="true" />
              </span>
              <span className="flex-1">
                <span className="block text-sm font-semibold text-ink-50">
                  Is another plan cheaper for you?
                </span>
                <span className="block text-xs text-ink-400">
                  See what this year's care would have cost under every plan available to you.
                </span>
              </span>
              <ArrowRight
                size={15}
                aria-hidden="true"
                className="shrink-0 text-tide-300 transition group-hover:translate-x-0.5"
              />
            </motion.button>

            {glance.next_steps.length > 0 && (
              <motion.section
                {...rise(0.26)}
                className="mt-4 overflow-hidden rounded-[1.25rem] border border-tide-300/20 bg-gradient-to-br from-tide-400/[0.08] to-transparent p-5"
                aria-label="Your next steps"
              >
                <h2 className="eyebrow flex items-center gap-2 !text-tide-300">
                  <CalendarClock size={13} aria-hidden="true" />
                  Your next steps
                </h2>
                <ol className="mt-3 grid gap-2 md:grid-cols-2">
                  {glance.next_steps.map((step, index) => {
                    const Icon = STEP_ICON[step.kind]
                    return (
                      <motion.li
                        key={`${step.kind}-${index}`}
                        initial={{ opacity: 0, x: -10 }}
                        animate={{ opacity: 1, x: 0 }}
                        transition={{ delay: 0.35 + index * 0.06, duration: 0.45, ease }}
                      >
                        <button
                          type="button"
                          onClick={() => ask(step.ask)}
                          className="panel interactive group flex w-full items-center gap-3 p-3 text-left"
                        >
                          <span
                            className={`flex size-9 shrink-0 items-center justify-center rounded-xl border ${
                              step.tone === 'urgent'
                                ? 'border-ember-400/30 bg-ember-500/10 text-ember-300'
                                : 'border-tide-300/20 bg-tide-400/10 text-tide-300'
                            }`}
                          >
                            <Icon size={16} aria-hidden="true" />
                          </span>
                          <span className="flex-1 text-sm text-ink-100">{step.title}</span>
                          <ArrowRight
                            size={15}
                            aria-hidden="true"
                            className="shrink-0 text-tide-300 transition group-hover:translate-x-0.5"
                          />
                        </button>
                      </motion.li>
                    )
                  })}
                </ol>
              </motion.section>
            )}

            <div className="mt-4 grid gap-4 lg:grid-cols-3">
              <Card
                title="Appeal deadlines"
                icon={FileWarning}
                count={glance.appeals.length}
                delay={0.32}
              >
                {glance.appeals.length === 0 ? (
                  <Empty>No denied claims waiting on an appeal.</Empty>
                ) : (
                  glance.appeals.map((appeal, index) => (
                    <AppealItem key={appeal.claim_id} appeal={appeal} index={index} onAsk={ask} />
                  ))
                )}
              </Card>

              <Card
                title="Open prior authorizations"
                icon={ClipboardCheck}
                count={glance.prior_authorizations.length}
                delay={0.38}
              >
                {glance.prior_authorizations.length === 0 ? (
                  <Empty>No prior authorizations in progress.</Empty>
                ) : (
                  glance.prior_authorizations.map((pa) => (
                    <PriorAuthItem key={pa.pa_id} pa={pa} onAsk={ask} />
                  ))
                )}
              </Card>

              <Card title="Refills due" icon={Pill} count={glance.refills.length} delay={0.44}>
                {glance.refills.length === 0 ? (
                  <Empty>No refills due in the next 30 days.</Empty>
                ) : (
                  glance.refills.map((refill, index) => (
                    <RefillItem
                      key={`${refill.drug_name}-${refill.next_due}`}
                      refill={refill}
                      index={index}
                    />
                  ))
                )}
              </Card>
            </div>

            <motion.footer
              {...rise(0.5)}
              className="mt-6 space-y-1.5 text-[0.72rem] leading-relaxed text-ink-500"
            >
              <p>{glance.notes.appeal_deadline}</p>
              <p>
                {glance.notes.refills} Plan limits come from public CMS Marketplace data; your
                balances, claims and refills are synthetic demo data. No AI model is used on this
                page.
              </p>
            </motion.footer>
          </>
        )}
      </div>
    </main>
  )
}
