import { useEffect, useState } from 'react'
import { AlertCircle, LoaderCircle } from 'lucide-react'
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { getSentiment } from '../../lib/admin'
import type { SentimentOverview } from '../../types/admin'
import AnalyticsChart from './AnalyticsChart'

function Stat({ label, value }: { label: string; value: string | number }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5">
      <p className="text-xs font-semibold text-slate-500">{label}</p>
      <p className="mt-3 text-2xl font-bold text-slate-900">{value}</p>
    </div>
  )
}

/** Phase 16: member sentiment on the admin dashboard, from live tables. */
export default function SentimentPanel() {
  const [data, setData] = useState<SentimentOverview | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    getSentiment(controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setData(result)
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Unable to load sentiment.')
        }
      })
    return () => controller.abort()
  }, [])

  return (
    <section className="space-y-4" aria-labelledby="sentiment-heading">
      <div>
        <h2 id="sentiment-heading" className="text-xl font-bold text-slate-900">
          Member sentiment
        </h2>
        <p className="mt-1 text-sm text-slate-500">
          Frustration scored by the local emotion model on every member message.
        </p>
      </div>

      {error && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-xl bg-red-50 p-4 text-sm text-red-700"
        >
          <AlertCircle size={18} />
          {error}
        </div>
      )}

      {!data && !error && (
        <div role="status" className="flex items-center gap-3 text-sm text-slate-500">
          <LoaderCircle className="animate-spin text-teal-700" size={18} />
          Loading sentiment...
        </div>
      )}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Scored messages" value={data.scored_messages} />
            <Stat
              label="Average frustration"
              value={
                data.avg_frustration === null ? 'Not available' : data.avg_frustration.toFixed(2)
              }
            />
            <Stat label="Frustrated conversations" value={data.conversations_by_mood.frustrated} />
            <Stat label="Handoffs for frustration" value={data.frustration_handoffs} />
          </div>

          <div className="grid gap-5 lg:grid-cols-2">
            <AnalyticsChart
              title="Conversations by mood"
              description="Mood from each conversation's rolling frustration score"
              data={[
                { name: 'calm', value: data.conversations_by_mood.calm },
                { name: 'tense', value: data.conversations_by_mood.tense },
                { name: 'frustrated', value: data.conversations_by_mood.frustrated },
              ]}
            />

            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <h3 className="font-semibold text-slate-900">Average frustration by day</h3>
              <p className="mt-1 text-xs text-slate-500">Mean score of member messages, 0 to 1</p>
              {data.by_day.length === 0 ? (
                <p className="mt-6 text-sm text-slate-500">No scored messages yet.</p>
              ) : (
                <div className="mt-4 h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={data.by_day}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="day" tick={{ fontSize: 12 }} />
                      <YAxis domain={[0, 1]} tick={{ fontSize: 12 }} />
                      <Tooltip />
                      <Line
                        type="monotone"
                        dataKey="avg_frustration"
                        name="Average frustration"
                        stroke="#0f766e"
                        strokeWidth={2}
                        dot={{ r: 3 }}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </section>
  )
}
