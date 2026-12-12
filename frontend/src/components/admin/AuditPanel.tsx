import { useEffect, useState } from 'react'
import { ShieldCheck, ShieldAlert, RefreshCw, Search, Link2 } from 'lucide-react'
import { motion } from 'motion/react'
import { getAuditLogs } from '../../lib/admin'
import type { AuditResponse } from '../../types/admin'
import CountUp from '../ui/CountUp'
import { ErrorBox, SectionHeading } from './ui'

function formatDetails(value: unknown): string {
  if (value === null || value === undefined) {
    return 'No additional details'
  }

  if (typeof value === 'string') return value

  return JSON.stringify(value, null, 2) ?? 'No additional details'
}

export default function AuditPanel() {
  const [data, setData] = useState<AuditResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [limit, setLimit] = useState(50)
  const [search, setSearch] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()

    getAuditLogs(limit, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return
        setData(result)
        setError(null)
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return

        setError(err instanceof Error ? err.message : 'Unable to load audit events.')
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      })

    return () => controller.abort()
  }, [limit, refreshKey])

  const query = search.trim().toLowerCase()

  const events = (data?.events ?? []).filter((event) =>
    `${event.id} ${event.event} ${event.user_id ?? ''} ${event.conversation_id ?? ''} ${event.hash}`
      .toLowerCase()
      .includes(query),
  )

  return (
    <section className="space-y-6">
      <SectionHeading
        eyebrow="Tamper evidence"
        title="Security audit logs"
        description="Recorded security activity and audit-chain integrity."
      >
        <button
          type="button"
          disabled={loading}
          onClick={() => {
            setLoading(true)
            setError(null)
            setRefreshKey((value) => value + 1)
          }}
          className="btn-ghost px-4 py-2.5 text-sm"
        >
          <RefreshCw size={16} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
          Refresh audit
        </button>
      </SectionHeading>

      {error && <ErrorBox>{error}</ErrorBox>}

      {loading && (
        <div
          role="status"
          className="flex items-center gap-3 rounded-xl border border-white/[0.06] bg-white/[0.02] p-4 text-sm text-ink-300"
        >
          <span
            className="h-[2px] w-24 overflow-hidden rounded-full bg-white/[0.08]"
            aria-hidden="true"
          >
            <span className="block h-full w-1/3 animate-scan rounded-full bg-tide-300" />
          </span>
          Retrieving audit records...
        </div>
      )}

      {data && (
        <>
          <motion.div
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
            className={`relative overflow-hidden rounded-[1.25rem] border p-5 ${
              data.chain.ok
                ? 'border-kelp-400/30 bg-gradient-to-r from-kelp-500/[0.14] via-kelp-500/[0.04] to-transparent'
                : 'border-ember-400/40 bg-gradient-to-r from-ember-500/[0.16] via-ember-500/[0.05] to-transparent'
            }`}
          >
            <div className="flex flex-wrap items-center gap-4">
              <span
                className={`relative flex size-14 items-center justify-center rounded-2xl ${
                  data.chain.ok ? 'bg-kelp-500/15 text-kelp-300' : 'bg-ember-500/15 text-ember-300'
                }`}
              >
                <span
                  className={`absolute inset-0 animate-pulse-ring rounded-2xl border ${
                    data.chain.ok ? 'border-kelp-300/50' : 'border-ember-300/50'
                  }`}
                />
                {data.chain.ok ? (
                  <ShieldCheck size={28} aria-hidden="true" />
                ) : (
                  <ShieldAlert size={28} aria-hidden="true" />
                )}
              </span>

              <div className="min-w-0 flex-1">
                <h3 className="display text-xl font-bold text-ink-50">
                  {data.chain.ok ? 'Audit chain intact' : 'Audit chain integrity issue'}
                </h3>

                <p className="mt-1 text-sm text-ink-300">
                  Records checked:{' '}
                  <CountUp value={data.chain.rows} className="font-mono text-ink-50" />
                </p>
              </div>

              <div className="hidden items-center gap-1 md:flex" aria-hidden="true">
                {Array.from({ length: 9 }, (_, i) => (
                  <motion.span
                    key={i}
                    initial={{ opacity: 0, scale: 0.5 }}
                    animate={{ opacity: 1, scale: 1 }}
                    transition={{ delay: 0.2 + i * 0.07 }}
                    className={`flex items-center ${
                      data.chain.ok ? 'text-kelp-300/70' : 'text-ember-300/70'
                    }`}
                  >
                    <Link2 size={16} />
                  </motion.span>
                ))}
              </div>
            </div>

            {data.chain.first_bad_id !== null && (
              <p className="mt-3 text-sm text-ember-300">
                First affected record: #{data.chain.first_bad_id}
              </p>
            )}

            {data.chain.reason && (
              <p className="mt-2 break-words text-sm text-ink-200">{data.chain.reason}</p>
            )}
          </motion.div>

          <motion.div
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.1, duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
            className="panel overflow-hidden"
          >
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] p-4">
              <div className="relative min-w-0 flex-1">
                <Search
                  size={17}
                  className="absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-400"
                  aria-hidden="true"
                />

                <input
                  type="search"
                  aria-label="Search audit events"
                  placeholder="Search events, IDs or hashes..."
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  className="field py-3 pl-10 pr-3 text-sm"
                />
              </div>

              <select
                aria-label="Number of audit events"
                value={limit}
                disabled={loading}
                onChange={(event) => {
                  setLoading(true)
                  setError(null)
                  setLimit(Number(event.target.value))
                }}
                className="field !w-auto cursor-pointer px-3 py-3 text-sm"
              >
                <option value={25}>Latest 25</option>
                <option value={50}>Latest 50</option>
                <option value={100}>Latest 100</option>
                <option value={200}>Latest 200</option>
              </select>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full min-w-[750px] text-left text-sm">
                <thead className="bg-white/[0.02]">
                  <tr>
                    {['ID', 'Event', 'Timestamp', 'User', 'Conversation', 'Hash', 'Details'].map(
                      (heading) => (
                        <th
                          key={heading}
                          scope="col"
                          className="eyebrow px-4 py-3 !text-[0.6rem] font-semibold"
                        >
                          {heading}
                        </th>
                      ),
                    )}
                  </tr>
                </thead>

                <tbody className="divide-y divide-white/[0.04]">
                  {events.map((event, index) => (
                    <motion.tr
                      key={event.id}
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      transition={{ delay: Math.min(index, 20) * 0.025 }}
                      className="align-top transition-colors hover:bg-tide-400/[0.04]"
                    >
                      <td className="px-4 py-3.5 font-mono text-xs text-ink-300">#{event.id}</td>

                      <td className="px-4 py-3.5">
                        <span
                          className={`chip !rounded-lg font-mono !text-[0.68rem] ${
                            event.event.includes('blocked')
                              ? 'border-ember-400/35 bg-ember-500/10 text-ember-300'
                              : 'border-tide-300/25 bg-tide-400/[0.08] text-tide-200'
                          }`}
                        >
                          {event.event}
                        </span>
                      </td>

                      <td className="px-4 py-3.5 text-xs text-ink-300">
                        {new Date(event.ts).toLocaleString()}
                      </td>

                      <td className="px-4 py-3.5 text-ink-200">{event.user_id ?? '—'}</td>

                      <td className="px-4 py-3.5 text-ink-200">{event.conversation_id ?? '—'}</td>

                      <td
                        className="max-w-[16rem] truncate px-4 py-3.5 font-mono text-[0.7rem] text-ink-400"
                        title={event.hash}
                      >
                        {event.hash}
                      </td>

                      <td className="px-4 py-3.5">
                        <details>
                          <summary className="cursor-pointer text-xs font-semibold text-tide-300">
                            View
                          </summary>

                          <pre className="mt-2 max-h-64 max-w-xs overflow-auto whitespace-pre-wrap break-all rounded-lg border border-white/[0.05] bg-abyss-950/70 p-3 font-mono text-[0.68rem] text-ink-200">
                            {formatDetails(event.details)}
                          </pre>
                        </details>
                      </td>
                    </motion.tr>
                  ))}
                </tbody>
              </table>

              {events.length === 0 && (
                <p className="p-12 text-center text-sm text-ink-400">No matching audit events.</p>
              )}
            </div>

            <div className="border-t border-white/[0.06] p-4 font-mono text-[0.68rem] text-ink-400">
              Showing {events.length} of {data.events.length} retrieved events.
            </div>
          </motion.div>
        </>
      )}
    </section>
  )
}
