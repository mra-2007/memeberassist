import { useEffect, useState } from 'react'
import {
  ShieldCheck,
  ShieldAlert,
  RefreshCw,
  Search,
  LoaderCircle,
  AlertCircle,
} from 'lucide-react'
import { getAuditLogs } from '../../lib/admin'
import type { AuditResponse } from '../../types/admin'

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

        setError(
          err instanceof Error
            ? err.message
            : 'Unable to load audit events.',
        )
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

      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-slate-900">
            Security audit logs
          </h2>

          <p className="mt-1 text-sm text-slate-500">
            Recorded security activity and audit-chain integrity.
          </p>
        </div>

        <button
          type="button"
          disabled={loading}
          onClick={() => {
            setLoading(true)
            setError(null)
            setRefreshKey((value) => value + 1)
          }}
          className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-teal-800 disabled:opacity-50"
        >
          <RefreshCw
            size={17}
            className={loading ? 'animate-spin' : ''}
          />
          Refresh audit
        </button>
      </div>

      {error && (
        <div role="alert" className="flex items-center gap-2 rounded-xl bg-red-50 p-4 text-sm text-red-700">
          <AlertCircle size={18} />
          {error}
        </div>
      )}

      {loading && (
        <div role="status" className="flex items-center gap-2 rounded-xl bg-white p-4 text-sm text-slate-600">
          <LoaderCircle className="animate-spin text-teal-700" />
          Retrieving audit records...
        </div>
      )}

      {data && (
        <>
          <div className={`rounded-2xl border p-5 ${
            data.chain.ok
              ? 'border-teal-200 bg-teal-50'
              : 'border-red-200 bg-red-50'
          }`}>
            <div className="flex items-center gap-3">
              {data.chain.ok
                ? <ShieldCheck size={32} className="text-teal-700" />
                : <ShieldAlert size={32} className="text-red-700" />}

              <div>
                <h3 className="font-bold text-slate-900">
                  {data.chain.ok
                    ? 'Audit chain intact'
                    : 'Audit chain integrity issue'}
                </h3>

                <p className="mt-1 text-sm text-slate-600">
                  Records checked: {data.chain.rows}
                </p>
              </div>
            </div>

            {data.chain.first_bad_id !== null && (
              <p className="mt-3 text-sm text-red-700">
                First affected record: #{data.chain.first_bad_id}
              </p>
            )}

            {data.chain.reason && (
              <p className="mt-2 break-words text-sm text-slate-700">
                {data.chain.reason}
              </p>
            )}
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white">

            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 p-4">

              <div className="relative min-w-0 flex-1">
                <Search
                  size={18}
                  className="absolute left-3 top-3 text-slate-400"
                />

                <input
                  type="search"
                  aria-label="Search audit events"
                  placeholder="Search events, IDs or hashes..."
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  className="w-full rounded-xl border border-slate-200 py-3 pl-10 pr-3 text-sm"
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
                className="rounded-xl border border-slate-200 bg-white p-3 text-sm"
              >
                <option value={25}>Latest 25</option>
                <option value={50}>Latest 50</option>
                <option value={100}>Latest 100</option>
                <option value={200}>Latest 200</option>
              </select>

            </div>

            <div className="overflow-x-auto">

              <table className="w-full min-w-[750px] text-left text-sm">

                <thead className="bg-slate-50 text-xs text-slate-500">
                  <tr>
                    {['ID', 'Event', 'Timestamp', 'User', 'Conversation', 'Hash', 'Details'].map((heading) => (
                      <th
                        key={heading}
                        scope="col"
                        className="px-4 py-3 font-semibold"
                      >
                        {heading}
                      </th>
                    ))}
                  </tr>
                </thead>

                <tbody className="divide-y divide-slate-100">

                  {events.map((event) => (
                    <tr key={event.id} className="align-top hover:bg-slate-50">
                      <td className="px-4 py-4">
                        #{event.id}
                      </td>

                      <td className="px-4 py-4">
                        <span className={`rounded-lg px-2 py-1 text-xs font-semibold ${
                          event.event.includes('blocked')
                            ? 'bg-red-100 text-red-700'
                            : 'bg-teal-50 text-teal-800'
                        }`}>
                          {event.event}
                        </span>
                      </td>

                      <td className="px-4 py-4 text-xs text-slate-600">
                        {new Date(event.ts).toLocaleString()}
                      </td>

                      <td className="px-4 py-4">
                        {event.user_id ?? '—'}
                      </td>

                      <td className="px-4 py-4">
                        {event.conversation_id ?? '—'}
                      </td>

                      <td className="px-4 py-4 font-mono text-xs">
                        {event.hash}
                      </td>

                      <td className="px-4 py-4">
                        <details>
                          <summary className="cursor-pointer font-semibold text-teal-700">
                            View
                          </summary>

                          <pre className="mt-2 max-h-64 max-w-xs overflow-auto whitespace-pre-wrap break-all rounded-lg bg-slate-100 p-3 text-xs">
                            {formatDetails(event.details)}
                          </pre>
                        </details>
                      </td>
                    </tr>
                  ))}

                </tbody>

              </table>

              {events.length === 0 && (
                <p className="p-12 text-center text-sm text-slate-500">
                  No matching audit events.
                </p>
              )}

            </div>

            <div className="border-t border-slate-200 p-4 text-xs text-slate-500">
              Showing {events.length} of {data.events.length} retrieved events.
            </div>

          </div>
        </>
      )}

    </section>
  )
}
