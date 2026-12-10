import { useEffect, useRef, useState } from 'react'
import {
  HeartPulse,
  Headphones,
  LogOut,
  RefreshCw,
  Clock,
  CheckCircle2,
  Inbox,
  UserRound,
  ShieldCheck,
  AlertCircle,
  LoaderCircle,
  MessageSquare,
} from 'lucide-react'
import { getHandoffs, resolveHandoff } from '../lib/agent'
import type { Handoff } from '../types/agent'
import type { User } from '../types/auth'

interface AgentProps {
  user: User
  signOut: () => Promise<void>
  error: string | null
}

type Filter = 'all' | 'open' | 'resolved'

function formatDate(value: string | null): string {
  if (!value) return 'Not available'

  const date = new Date(value)

  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString()
}

function formatTrigger(value: string): string {
  return value.replaceAll('_', ' ')
}

function isResolved(handoff: Handoff): boolean {
  return handoff.status === 'resolved'
}

function StatCard({
  label,
  value,
}: {
  label: string
  value: number | string
}) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4">
      <p className="text-xs font-medium text-slate-500">
        {label}
      </p>
      <p className="mt-2 text-3xl font-bold text-teal-800">
        {value}
      </p>
    </div>
  )
}

export default function Agent({
  user,
  signOut,
  error: authError,
}: AgentProps) {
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

        setError(
          err instanceof Error
            ? err.message
            : 'Unable to load support requests.',
        )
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

  const selected =
    filtered.find((handoff) => handoff.id === selectedId) ??
    filtered[0] ??
    null

  async function handleResolve() {
    if (
      !selected ||
      isResolved(selected) ||
      resolvingRef.current ||
      refreshing
    ) return

    resolvingRef.current = true
    setResolving(true)
    setError(null)
    setNotice('')

    try {
      const updated = await resolveHandoff(selected.id)

      setHandoffs((previous) =>
        previous.map((handoff) =>
          handoff.id === updated.id ? updated : handoff,
        ),
      )

      setNotice(`Request #${updated.id} marked as resolved.`)
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Unable to resolve this request.',
      )
    } finally {
      resolvingRef.current = false
      setResolving(false)
    }
  }

  return (
    <main className="min-h-dvh bg-slate-50">

      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 bg-white px-5 py-4 lg:px-8">
        <div className="flex items-center gap-3">
          <div className="rounded-xl bg-teal-700 p-3 text-white">
            <HeartPulse size={24} />
          </div>

          <div>
            <h1 className="text-lg font-bold text-slate-900">
              MemberAssist
            </h1>
            <p className="text-xs text-slate-500">
              Agent Console
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-800">
            Synthetic Data Demo
          </span>

          <span className="text-sm text-slate-600">
            {user.display_name}
          </span>

          <button
            type="button"
            onClick={() => void signOut().catch(() => undefined)}
            className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm hover:bg-slate-100"
          >
            <LogOut size={16} />
            Sign out
          </button>
        </div>
      </header>

      <div className="mx-auto max-w-[1600px] p-4 lg:p-8">

        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="flex items-center gap-2 text-2xl font-bold text-slate-900">
              <Headphones className="text-teal-700" />
              Support workspace
            </h2>

            <p className="mt-1 text-sm text-slate-500">
              Review and resolve escalated member conversations.
            </p>
          </div>

          <button
            type="button"
            disabled={refreshing || resolving}
            onClick={() => refreshRef.current?.()}
            className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-teal-800 hover:bg-teal-50 disabled:opacity-50"
          >
            <RefreshCw
              size={17}
              className={refreshing ? 'animate-spin' : ''}
            />
            Refresh queue
          </button>
        </div>

        <div className="mt-6 grid grid-cols-3 gap-3">
          <StatCard
            label="Total requests"
            value={lastUpdated ? handoffs.length : '—'}
          />
          <StatCard
            label="Pending"
            value={lastUpdated ? pendingCount : '—'}
          />
          <StatCard
            label="Resolved"
            value={lastUpdated ? resolvedCount : '—'}
          />
        </div>

        {(error || authError) && (
          <div role="alert" className="mt-4 flex items-center gap-2 rounded-xl bg-red-50 p-4 text-sm text-red-700">
            <AlertCircle size={18} />
            {error || authError}
          </div>
        )}

        {notice && (
          <div role="status" className="mt-4 rounded-xl bg-teal-50 p-4 text-sm text-teal-800">
            {notice}
          </div>
        )}

        <div className="mt-6 grid gap-5 lg:grid-cols-[340px_minmax(0,1fr)]">

          <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white">

            <div className="border-b border-slate-200 p-4">
              <h3 className="font-bold text-slate-900">
                Handoff queue
              </h3>

              <div className="mt-3 flex gap-2">
                {(['all', 'open', 'resolved'] as const).map((item) => (
                  <button
                    key={item}
                    type="button"
                    aria-pressed={filter === item}
                    onClick={() => setFilter(item)}
                    className={`rounded-lg px-3 py-2 text-xs font-semibold capitalize ${
                      filter === item
                        ? 'bg-teal-700 text-white'
                        : 'bg-slate-100 text-slate-600'
                    }`}
                  >
                    {item}
                  </button>
                ))}
              </div>
            </div>

            <div className="max-h-[650px] overflow-y-auto p-3">

              {loading ? (
                <div role="status" className="flex items-center justify-center gap-2 p-8 text-sm text-slate-500">
                  <LoaderCircle size={18} className="animate-spin" />
                  Loading requests...
                </div>
              ) : filtered.length === 0 ? (
                <div className="p-8 text-center text-sm text-slate-500">
                  <Inbox size={32} className="mx-auto mb-3" />
                  {lastUpdated
                    ? 'No matching support requests.'
                    : 'Queue unavailable.'}
                </div>
              ) : (
                filtered.map((handoff) => (
                  <button
                    key={handoff.id}
                    type="button"
                    aria-pressed={selected?.id === handoff.id}
                    onClick={() => {
                      setSelectedId(handoff.id)
                      setNotice('')
                    }}
                    className={`mb-2 w-full rounded-xl border p-4 text-left ${
                      selected?.id === handoff.id
                        ? 'border-teal-500 bg-teal-50'
                        : 'border-slate-200 hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs font-semibold text-slate-500">
                        Request #{handoff.id}
                      </span>

                      <span className={`rounded-full px-2 py-1 text-xs font-medium ${
                        isResolved(handoff)
                          ? 'bg-teal-100 text-teal-800'
                          : 'bg-amber-100 text-amber-800'
                      }`}>
                        {handoff.status}
                      </span>
                    </div>

                    <p className="mt-2 font-semibold text-slate-900">
                      {handoff.member.display_name}
                    </p>

                    <p className="mt-1 text-xs capitalize text-slate-500">
                      {formatTrigger(handoff.trigger)}
                    </p>

                    <p className="mt-2 text-xs text-slate-400">
                      {formatDate(handoff.created_at)}
                    </p>
                  </button>
                ))
              )}

            </div>

            <div className="border-t border-slate-200 p-4 text-xs text-slate-500">
              <p className="flex items-center gap-2">
                <RefreshCw size={14} />
                Auto-refresh every 10 seconds
              </p>

              <p className="mt-2">
                Last updated: {lastUpdated ?? 'Not yet'}
              </p>
            </div>

          </section>

          <section className="min-w-0 rounded-2xl border border-slate-200 bg-white">

            {!selected ? (
              <div className="p-12 text-center text-slate-500">
                <MessageSquare size={40} className="mx-auto mb-4" />
                Select a support request to view its details.
              </div>
            ) : (
              <div className="p-5 lg:p-6">

                <div className="flex flex-wrap items-center justify-between gap-3">
                  <h3 className="text-xl font-bold text-slate-900">
                    Request #{selected.id}
                  </h3>

                  <button
                    type="button"
                    disabled={isResolved(selected) || resolving || refreshing}
                    onClick={() => void handleResolve()}
                    className="flex items-center gap-2 rounded-xl bg-teal-700 px-4 py-3 text-sm font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
                  >
                    <CheckCircle2 size={18} />
                    {isResolved(selected)
                      ? 'Resolved'
                      : resolving
                        ? 'Resolving...'
                        : 'Mark as resolved'}
                  </button>
                </div>

                <div className="mt-5 grid gap-3 sm:grid-cols-2">

                  <div className="rounded-xl bg-slate-50 p-4">
                    <p className="flex items-center gap-2 text-xs font-semibold text-slate-500">
                      <UserRound size={16} />
                      MEMBER
                    </p>

                    <p className="mt-2 font-semibold text-slate-900">
                      {selected.member.display_name}
                    </p>

                    <p className="mt-1 text-xs text-slate-500">
                      ID: {selected.member.member_id ?? 'Not available'}
                    </p>
                  </div>

                  <div className="rounded-xl bg-slate-50 p-4">
                    <p className="flex items-center gap-2 text-xs font-semibold text-slate-500">
                      <Clock size={16} />
                      ESCALATION
                    </p>

                    <p className="mt-2 text-sm font-semibold capitalize">
                      {formatTrigger(selected.trigger)}
                    </p>

                    <p className="mt-1 text-xs text-slate-500">
                      {formatDate(selected.created_at)}
                    </p>
                  </div>

                </div>

                <div className="mt-4 rounded-xl border border-teal-100 bg-teal-50 p-4 text-sm text-teal-900">
                  <p className="flex items-center gap-2 font-semibold">
                    <ShieldCheck size={18} />
                    Privacy status
                  </p>

                  <p className="mt-2">
                    {selected.unmasked
                      ? 'Authorized member information is available.'
                      : 'The transcript contains masked information.'}
                  </p>
                </div>

                <div className="mt-5 rounded-xl border border-slate-200 p-4">
                  <h4 className="font-semibold text-slate-900">
                    Conversation summary
                  </h4>

                  <p className="mt-2 whitespace-pre-wrap break-words text-sm leading-relaxed text-slate-600">
                    {selected.summary || 'No summary available.'}
                  </p>

                  <p className="mt-3 text-xs text-slate-500">
                    Maximum frustration score: {selected.max_frustration}
                  </p>

                  {selected.resolved_at && (
                    <p className="mt-2 text-xs text-slate-500">
                      Resolved at: {formatDate(selected.resolved_at)}
                    </p>
                  )}
                </div>

                <h4 className="mt-6 font-bold text-slate-900">
                  Conversation transcript
                </h4>

                <div className="mt-4 max-h-[500px] space-y-4 overflow-y-auto rounded-xl bg-slate-50 p-4">

                  {selected.transcript.length === 0 && (
                    <p className="text-sm text-slate-500">
                      No transcript available.
                    </p>
                  )}

                  {selected.transcript.map((message, index) => (
                    <article
                      key={`${message.at}-${index}`}
                      className={`flex ${
                        message.role === 'user'
                          ? 'justify-end'
                          : 'justify-start'
                      }`}
                    >
                      <div className="max-w-[90%] min-w-0">
                        <p className="mb-1 text-xs font-semibold capitalize text-slate-500">
                          {message.role} · {formatDate(message.at)}
                        </p>

                        <div className={`whitespace-pre-wrap break-words rounded-xl p-3 text-sm leading-relaxed ${
                          message.role === 'user'
                            ? 'bg-teal-700 text-white'
                            : 'border border-slate-200 bg-white text-slate-800'
                        }`}>
                          {message.text}
                        </div>

                        {message.path && (
                          <p className="mt-1 text-xs text-slate-500">
                            Path: {message.path}
                          </p>
                        )}
                      </div>
                    </article>
                  ))}

                </div>

              </div>
            )}

          </section>

        </div>

      </div>
    </main>
  )
}
