import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import {
  Headphones,
  RefreshCw,
  Clock,
  CheckCircle2,
  Inbox,
  UserRound,
  ShieldCheck,
  AlertCircle,
  MessageSquare,
} from 'lucide-react'
import { getHandoffs, resolveHandoff } from '../lib/agent'
import FrustrationTrend from '../components/agent/FrustrationTrend'
import CopilotPanel from '../components/agent/CopilotPanel'
import type { Handoff } from '../types/agent'
import type { User } from '../types/auth'
import AppHeader from '../components/ui/AppHeader'
import CountUp from '../components/ui/CountUp'
import { trackSpotlight } from '../components/ui/spotlight'

interface AgentProps {
  user: User
  signOut: () => Promise<void>
  error: string | null
}

type Filter = 'all' | 'open' | 'resolved'

function formatDate(value: string | null): string {
  if (!value) return 'Not available'

  const date = new Date(value)

  return Number.isNaN(date.getTime()) ? value : date.toLocaleString()
}

function formatTrigger(value: string): string {
  return value.replaceAll('_', ' ')
}

function isResolved(handoff: Handoff): boolean {
  return handoff.status === 'resolved'
}

const ease = [0.16, 1, 0.3, 1] as const

function StatCard({
  label,
  value,
  tone,
  index,
}: {
  label: string
  value: number | string
  tone: string
  index: number
}) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 0.1 + index * 0.08, duration: 0.6, ease }}
      onPointerMove={trackSpotlight}
      className="panel spotlight overflow-hidden p-4 sm:p-5"
    >
      <span aria-hidden="true" className={`absolute inset-x-0 top-0 h-px ${tone}`} />
      <p className="eyebrow">{label}</p>
      <p className="display mt-2 text-3xl font-bold text-ink-50 sm:text-4xl">
        <CountUp value={value} />
      </p>
    </motion.div>
  )
}

export default function Agent({ user, signOut, error: authError }: AgentProps) {
  const [handoffs, setHandoffs] = useState<Handoff[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [filter, setFilter] = useState<Filter>('all')
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [resolving, setResolving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lastUpdated, setLastUpdated] = useState<string | null>(null)
  const [notice, setNotice] = useState('')

  const refreshRef = useRef<(() => void) | null>(null)
  const resolvingRef = useRef(false)

  useEffect(() => {
    let active = true
    let controller: AbortController | null = null

    async function loadQueue() {
      if (!active || controller || resolvingRef.current) return

      controller = new AbortController()
      setRefreshing(true)

      try {
        const result = await getHandoffs(controller.signal)

        if (!active) return

        setHandoffs(result)
        setLastUpdated(new Date().toLocaleTimeString())
        setError(null)
      } catch (err) {
        if (!active || controller.signal.aborted) return

        setError(err instanceof Error ? err.message : 'Unable to load support requests.')
      } finally {
        controller = null

        if (active) {
          setLoading(false)
          setRefreshing(false)
        }
      }
    }

    refreshRef.current = () => void loadQueue()

    const initial = window.setTimeout(() => {
      void loadQueue()
    }, 0)

    const interval = window.setInterval(() => {
      void loadQueue()
    }, 10000)

    return () => {
      active = false
      controller?.abort()
      window.clearTimeout(initial)
      window.clearInterval(interval)
      refreshRef.current = null
    }
  }, [])

  const resolvedCount = handoffs.filter(isResolved).length
  const pendingCount = handoffs.length - resolvedCount

  const filtered = handoffs.filter((handoff) => {
    if (filter === 'all') return true
    if (filter === 'resolved') return isResolved(handoff)
    return !isResolved(handoff)
  })

  const selected = filtered.find((handoff) => handoff.id === selectedId) ?? filtered[0] ?? null

  async function handleResolve() {
    if (!selected || isResolved(selected) || resolvingRef.current || refreshing) return

    resolvingRef.current = true
    setResolving(true)
    setError(null)
    setNotice('')

    try {
      const updated = await resolveHandoff(selected.id)

      setHandoffs((previous) =>
        previous.map((handoff) => (handoff.id === updated.id ? updated : handoff)),
      )

      setNotice(`Request #${updated.id} marked as resolved.`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to resolve this request.')
    } finally {
      resolvingRef.current = false
      setResolving(false)
    }
  }

  return (
    <main className="min-h-dvh">
      <AppHeader
        subtitle="Agent console"
        displayName={user.display_name}
        role={user.role}
        onSignOut={() => void signOut().catch(() => undefined)}
      />

      <div className="relative z-10 mx-auto max-w-[1600px] p-4 lg:p-8">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <motion.div
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, ease }}
          >
            <p className="eyebrow flex items-center gap-2 !text-tide-300">
              <Headphones size={13} aria-hidden="true" />
              Human handoff
            </p>
            <h2 className="display mt-2 text-3xl font-bold text-ink-50">Support workspace</h2>

            <p className="mt-1 text-sm text-ink-300">
              Review and resolve escalated member conversations.
            </p>
          </motion.div>

          <button
            type="button"
            disabled={refreshing || resolving}
            onClick={() => refreshRef.current?.()}
            className="btn-ghost px-4 py-2.5 text-sm"
          >
            <RefreshCw size={16} className={refreshing ? 'animate-spin' : ''} aria-hidden="true" />
            Refresh queue
          </button>
        </div>

        <div className="mt-6 grid grid-cols-3 gap-3 lg:gap-4">
          <StatCard
            index={0}
            label="Total requests"
            value={lastUpdated ? handoffs.length : '—'}
            tone="bg-gradient-to-r from-transparent via-tide-300 to-transparent"
          />
          <StatCard
            index={1}
            label="Pending"
            value={lastUpdated ? pendingCount : '—'}
            tone="bg-gradient-to-r from-transparent via-signal-400 to-transparent"
          />
          <StatCard
            index={2}
            label="Resolved"
            value={lastUpdated ? resolvedCount : '—'}
            tone="bg-gradient-to-r from-transparent via-kelp-400 to-transparent"
          />
        </div>

        <AnimatePresence>
          {(error || authError) && (
            <motion.div
              role="alert"
              initial={{ opacity: 0, y: -6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className="mt-4 flex items-center gap-2 rounded-xl border border-ember-400/30 bg-ember-500/10 p-4 text-sm text-ember-300"
            >
              <AlertCircle size={18} />
              {error || authError}
            </motion.div>
          )}
        </AnimatePresence>

        <AnimatePresence>
          {notice && (
            <motion.div
              role="status"
              initial={{ opacity: 0, y: -6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className="mt-4 flex items-center gap-2 rounded-xl border border-kelp-400/30 bg-kelp-500/10 p-4 text-sm text-kelp-300"
            >
              <CheckCircle2 size={18} aria-hidden="true" />
              {notice}
            </motion.div>
          )}
        </AnimatePresence>

        <div className="mt-6 grid gap-5 lg:grid-cols-[360px_minmax(0,1fr)]">
          <motion.section
            initial={{ opacity: 0, x: -16 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ delay: 0.2, duration: 0.6, ease }}
            className="panel flex flex-col overflow-hidden"
          >
            <div className="border-b border-white/[0.06] p-4">
              <div className="flex items-center justify-between">
                <h3 className="display font-bold text-ink-50">Handoff queue</h3>
                <span className="flex items-center gap-1.5 text-xs font-semibold text-kelp-300">
                  <span className={`size-1.5 rounded-full bg-kelp-400 animate-pulse`} />
                  Live
                </span>
              </div>

              <div className="mt-3 flex gap-1 rounded-xl border border-white/[0.06] bg-abyss-950/50 p-1">
                {(['all', 'open', 'resolved'] as const).map((item) => (
                  <button
                    key={item}
                    type="button"
                    aria-pressed={filter === item}
                    onClick={() => setFilter(item)}
                    className={`relative flex-1 rounded-lg px-3 py-1.5 text-xs font-semibold capitalize transition-colors ${
                      filter === item ? 'text-abyss-950' : 'text-ink-300 hover:text-ink-50'
                    }`}
                  >
                    {filter === item && (
                      <motion.span
                        layoutId="agent-filter"
                        className="absolute inset-0 rounded-lg bg-gradient-to-r from-tide-300 to-tide-400"
                        transition={{ type: 'spring', stiffness: 420, damping: 34 }}
                      />
                    )}
                    <span className="relative">{item}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className="max-h-[650px] flex-1 overflow-y-auto p-3">
              {loading ? (
                <div role="status" className="space-y-2">
                  <span className="sr-only">Loading requests...</span>
                  {[0, 1, 2, 3].map((row) => (
                    <div key={row} className="skeleton h-[92px]" />
                  ))}
                </div>
              ) : filtered.length === 0 ? (
                <div className="p-8 text-center text-sm text-ink-400">
                  <Inbox size={32} className="mx-auto mb-3 text-ink-500" />
                  {lastUpdated ? 'No matching support requests.' : 'Queue unavailable.'}
                </div>
              ) : (
                <AnimatePresence initial={true}>
                  {filtered.map((handoff, index) => {
                    const active = selected?.id === handoff.id
                    return (
                      <motion.button
                        key={handoff.id}
                        type="button"
                        layout
                        aria-pressed={active}
                        onClick={() => {
                          setSelectedId(handoff.id)
                          setNotice('')
                        }}
                        initial={{ opacity: 0, x: -12 }}
                        animate={{ opacity: 1, x: 0 }}
                        exit={{ opacity: 0, x: 12 }}
                        transition={{ delay: Math.min(index, 8) * 0.04, duration: 0.35 }}
                        className={`relative mb-2 w-full overflow-hidden rounded-xl border p-4 text-left transition-colors ${
                          active
                            ? 'border-tide-300/50 bg-tide-400/[0.08]'
                            : 'border-white/[0.06] bg-white/[0.02] hover:border-white/15 hover:bg-white/[0.04]'
                        }`}
                      >
                        {active && (
                          <motion.span
                            layoutId="agent-selected"
                            className="absolute inset-y-3 left-0 w-[3px] rounded-r-full bg-tide-300"
                          />
                        )}
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="text-[0.72rem] font-medium text-ink-400">
                            Request #{handoff.id}
                          </span>

                          <span
                            className={`chip !py-0.5 ${
                              isResolved(handoff)
                                ? 'border-kelp-400/35 bg-kelp-500/10 text-kelp-300'
                                : 'border-signal-400/35 bg-signal-400/10 text-signal-300'
                            }`}
                          >
                            <span
                              aria-hidden="true"
                              className={`size-1.5 rounded-full ${
                                isResolved(handoff) ? 'bg-kelp-400' : 'animate-pulse bg-signal-400'
                              }`}
                            />
                            {handoff.status}
                          </span>
                        </div>

                        <p className="mt-2 font-semibold text-ink-50">
                          {handoff.member.display_name}
                        </p>

                        <p className="mt-0.5 text-xs capitalize text-ink-300">
                          {formatTrigger(handoff.trigger)}
                        </p>

                        <p className="mt-2 text-[0.68rem] text-ink-500">
                          {formatDate(handoff.created_at)}
                        </p>
                      </motion.button>
                    )
                  })}
                </AnimatePresence>
              )}
            </div>

            <div className="border-t border-white/[0.06] p-4 text-xs text-ink-400">
              <p className="flex items-center gap-2">
                <RefreshCw size={13} aria-hidden="true" />
                Auto-refresh every 10 seconds
              </p>

              <p className="mt-1.5 text-[0.7rem]">Last updated: {lastUpdated ?? 'Not yet'}</p>
            </div>
          </motion.section>

          <motion.section
            initial={{ opacity: 0, x: 16 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ delay: 0.28, duration: 0.6, ease }}
            className="panel min-w-0"
          >
            {!selected ? (
              <div className="p-12 text-center text-ink-400">
                <MessageSquare size={40} className="mx-auto mb-4 text-ink-500" />
                Select a support request to view its details.
              </div>
            ) : (
              <AnimatePresence mode="wait">
                <motion.div
                  key={selected.id}
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -10 }}
                  transition={{ duration: 0.3, ease }}
                  className="p-5 lg:p-6"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                      <p className="eyebrow">Escalated conversation</p>
                      <h3 className="display mt-1 text-2xl font-bold text-ink-50">
                        Request #{selected.id}
                      </h3>
                    </div>

                    <button
                      type="button"
                      disabled={isResolved(selected) || resolving || refreshing}
                      onClick={() => void handleResolve()}
                      className="btn-primary px-4 py-3 text-sm"
                    >
                      <CheckCircle2 size={18} aria-hidden="true" />
                      {isResolved(selected)
                        ? 'Resolved'
                        : resolving
                          ? 'Resolving...'
                          : 'Mark as resolved'}
                    </button>
                  </div>

                  <div className="mt-5 grid gap-3 sm:grid-cols-2">
                    <div className="rounded-xl border border-white/[0.06] bg-white/[0.025] p-4">
                      <p className="eyebrow flex items-center gap-2">
                        <UserRound size={13} aria-hidden="true" />
                        Member
                      </p>

                      <p className="mt-2 font-semibold text-ink-50">
                        {selected.member.display_name}
                      </p>

                      <p className="mt-1 font-mono text-xs text-ink-400">
                        ID: {selected.member.member_id ?? 'Not available'}
                      </p>
                    </div>

                    <div className="rounded-xl border border-white/[0.06] bg-white/[0.025] p-4">
                      <p className="eyebrow flex items-center gap-2">
                        <Clock size={13} aria-hidden="true" />
                        Escalation
                      </p>

                      <p className="mt-2 text-sm font-semibold capitalize text-ink-50">
                        {formatTrigger(selected.trigger)}
                      </p>

                      <p className="mt-1 text-xs text-ink-400">{formatDate(selected.created_at)}</p>
                    </div>
                  </div>

                  <div className="mt-3 flex items-start gap-3 rounded-xl border border-tide-300/20 bg-tide-400/[0.06] p-4 text-sm">
                    <ShieldCheck
                      size={18}
                      className="mt-0.5 shrink-0 text-tide-300"
                      aria-hidden="true"
                    />
                    <div>
                      <p className="font-semibold text-tide-100">Privacy status</p>
                      <p className="mt-1 text-ink-300">
                        {selected.unmasked
                          ? 'Authorized member information is available.'
                          : 'The transcript contains masked information.'}
                      </p>
                    </div>
                  </div>

                  <div className="mt-3 rounded-xl border border-white/[0.06] bg-white/[0.02] p-4">
                    <h4 className="font-semibold text-ink-50">Conversation summary</h4>

                    <p className="mt-2 whitespace-pre-wrap break-words text-sm leading-relaxed text-ink-200">
                      {selected.summary || 'No summary available.'}
                    </p>

                    <FrustrationTrend
                      sentiment={selected.sentiment}
                      maxFrustration={selected.max_frustration}
                    />

                    {selected.resolved_at && (
                      <p className="mt-2 text-xs text-ink-400">
                        Resolved at: {formatDate(selected.resolved_at)}
                      </p>
                    )}
                  </div>

                  <CopilotPanel
                    handoff={selected}
                    onSent={(updated) =>
                      setHandoffs((previous) =>
                        previous.map((item) => (item.id === updated.id ? updated : item)),
                      )
                    }
                  />

                  <h4 className="display mt-6 font-bold text-ink-50">Conversation transcript</h4>

                  <div className="mt-3 max-h-[500px] space-y-4 overflow-y-auto rounded-xl border border-white/[0.05] bg-abyss-950/50 p-4">
                    {selected.transcript.length === 0 && (
                      <p className="text-sm text-ink-400">No transcript available.</p>
                    )}

                    {selected.transcript.map((message, index) => (
                      <motion.article
                        key={`${message.at}-${index}`}
                        initial={{ opacity: 0, y: 8 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ delay: Math.min(index, 10) * 0.04 }}
                        className={`flex ${
                          message.role === 'user' ? 'justify-end' : 'justify-start'
                        }`}
                      >
                        <div className="min-w-0 max-w-[90%]">
                          <p
                            className={`mb-1 text-[0.68rem] font-semibold capitalize text-ink-400 ${
                              message.role === 'user' ? 'text-right' : ''
                            }`}
                          >
                            {message.role} · {formatDate(message.at)}
                          </p>

                          <div
                            className={`whitespace-pre-wrap break-words rounded-xl px-3.5 py-2.5 text-sm leading-relaxed ${
                              message.role === 'user'
                                ? 'rounded-tr-sm border border-tide-300/25 bg-gradient-to-br from-tide-700 to-[#08462e] text-ink-50'
                                : 'rounded-tl-sm border border-white/[0.07] bg-abyss-800 text-ink-100'
                            }`}
                          >
                            {message.text}
                          </div>

                          {message.path && (
                            <p className="mt-1 text-[0.68rem] text-ink-500">Path: {message.path}</p>
                          )}
                        </div>
                      </motion.article>
                    ))}
                  </div>
                </motion.div>
              </AnimatePresence>
            )}
          </motion.section>
        </div>
      </div>
    </main>
  )
}
