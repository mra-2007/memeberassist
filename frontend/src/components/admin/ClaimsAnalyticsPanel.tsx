import { useEffect, useState } from 'react'
import { AlertCircle, LoaderCircle } from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  formatDays,
  formatLatency,
  formatMoney,
  formatPercentage,
  getAnalytics,
  toChartData,
} from '../../lib/admin'
import type { AnalyticsResponse } from '../../types/admin'
import AnalyticsChart from './AnalyticsChart'

function Stat({
  label,
  value,
  note,
  small = false,
}: {
  label: string
  value: string | number
  note?: string
  small?: boolean
}) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5">
      <p className="text-xs font-semibold text-slate-500">{label}</p>
      <p className={`mt-3 font-bold text-slate-900 ${small ? 'text-base' : 'text-2xl'}`}>{value}</p>
      {note && <p className="mt-2 text-xs text-slate-500">{note}</p>}
    </div>
  )
}

function Card({
  title,
  description,
  children,
}: {
  title: string
  description: string
  children: React.ReactNode
}) {
  return (
    <section className="min-w-0 rounded-2xl border border-slate-200 bg-white p-5">
      <h3 className="font-bold text-slate-900">{title}</h3>
      <p className="mt-1 text-xs text-slate-500">{description}</p>
      {children}
    </section>
  )
}

function Empty() {
  return (
    <div className="flex h-64 items-center justify-center text-sm text-slate-500">
      No activity recorded yet.
    </div>
  )
}

interface CostRow {
  code: string
  label: string | null
  claims: number
  allowed: number
}

function CostTable({ rows, codeLabel }: { rows: CostRow[]; codeLabel: string }) {
  if (rows.length === 0) return <Empty />
  const max = Math.max(...rows.map((r) => r.allowed), 1)
  return (
    <table className="mt-4 w-full text-sm">
      <thead>
        <tr className="text-left text-xs text-slate-500">
          <th className="pb-2 font-semibold">{codeLabel}</th>
          <th className="pb-2 text-right font-semibold">Claims</th>
          <th className="pb-2 text-right font-semibold">Allowed cost</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.code} className="border-t border-slate-100 align-top">
            <td className="py-2 pr-3">
              <span className="font-mono text-xs font-semibold text-teal-800">{r.code}</span>
              {r.label && <span className="ml-2 text-slate-700">{r.label}</span>}
              <div className="mt-1 h-1.5 rounded bg-slate-100">
                <div
                  className="h-1.5 rounded bg-teal-600"
                  style={{ width: `${(r.allowed / max) * 100}%` }}
                />
              </div>
            </td>
            <td className="py-2 text-right text-slate-700">{r.claims}</td>
            <td className="py-2 text-right font-semibold text-slate-900">
              {formatMoney(r.allowed)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** Phase 17: claims & utilization analytics and chatbot quality, from live tables. */
export default function ClaimsAnalyticsPanel() {
  const [data, setData] = useState<AnalyticsResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    getAnalytics(controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setData(result)
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : 'Unable to load analytics.')
        }
      })
    return () => controller.abort()
  }, [])

  return (
    <section className="space-y-6" aria-labelledby="analytics-heading">
      <div>
        <h2 id="analytics-heading" className="text-xl font-bold text-slate-900">
          Claims and utilization analytics
        </h2>
        <p className="mt-1 text-sm text-slate-500">
          Cost, denials and prior-authorization turnaround from the synthetic claims tables.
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
          Loading analytics...
        </div>
      )}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Total allowed cost" value={formatMoney(data.claims.total_allowed)} />
            <Stat
              label="PA requests"
              value={data.prior_auth.total}
              note={`${data.prior_auth.decided} decided, ${data.prior_auth.open} open`}
            />
            <Stat
              label="PA turnaround (median)"
              value={formatDays(data.prior_auth.median_days)}
              note={`Average ${formatDays(data.prior_auth.avg_days)}, longest ${formatDays(data.prior_auth.max_days)}`}
            />
            <Stat
              label="PA turnaround by outcome"
              small
              value={
                Object.keys(data.prior_auth.avg_days_by_outcome).length === 0
                  ? 'Not available'
                  : Object.entries(data.prior_auth.avg_days_by_outcome)
                      .map(([k, v]) => `${k.toLowerCase()} ${v.toFixed(1)}d`)
                      .join(' · ')
              }
            />
          </div>

          <div className="grid gap-5 lg:grid-cols-2">
            <Card title="Claims and cost by month" description="By date of service">
              {data.claims.by_month.length === 0 ? (
                <Empty />
              ) : (
                <div className="mt-4 h-72">
                  <ResponsiveContainer width="100%" height="100%">
                    <ComposedChart data={data.claims.by_month}>
                      <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" />
                      <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                      <YAxis yAxisId="cost" tick={{ fontSize: 11 }} width={60} />
                      <YAxis
                        yAxisId="count"
                        orientation="right"
                        allowDecimals={false}
                        tick={{ fontSize: 11 }}
                        width={35}
                      />
                      <Tooltip />
                      <Legend />
                      <Bar
                        yAxisId="cost"
                        dataKey="plan_paid"
                        name="Plan paid ($)"
                        stackId="cost"
                        fill="#0f766e"
                      />
                      <Bar
                        yAxisId="cost"
                        dataKey="member_paid"
                        name="Member paid ($)"
                        stackId="cost"
                        fill="#14b8a6"
                        radius={[6, 6, 0, 0]}
                      />
                      <Line
                        yAxisId="count"
                        type="monotone"
                        dataKey="claims"
                        name="Claims"
                        stroke="#d97706"
                        strokeWidth={2}
                      />
                    </ComposedChart>
                  </ResponsiveContainer>
                </div>
              )}
            </Card>

            <Card
              title="Denial rate by reason"
              description="Denied claims per reason, as a share of all claims"
            >
              {data.claims.denials_by_reason.length === 0 ? (
                <Empty />
              ) : (
                <div className="mt-4 h-72">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={data.claims.denials_by_reason.map((d) => ({
                        name: d.code.replaceAll('_', ' '),
                        rate: Math.round((d.rate ?? 0) * 1000) / 10,
                        reason: d.reason,
                      }))}
                      layout="vertical"
                      margin={{ left: 20, right: 20 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#e2e8f0" />
                      <XAxis type="number" unit="%" tick={{ fontSize: 11 }} />
                      <YAxis type="category" dataKey="name" tick={{ fontSize: 11 }} width={120} />
                      <Tooltip
                        formatter={(value) => [`${String(value)}%`, 'Denial rate']}
                        labelFormatter={(label) => {
                          const row = data.claims.denials_by_reason.find(
                            (d) => d.code.replaceAll('_', ' ') === label,
                          )
                          return row?.reason ? `${String(label)}: ${row.reason}` : String(label)
                        }}
                      />
                      <Bar dataKey="rate" fill="#e11d48" radius={[0, 6, 6, 0]} maxBarSize={28} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </Card>

            <Card
              title="Top procedures by cost"
              description="Total allowed cost per procedure code"
            >
              <CostTable
                codeLabel="Procedure"
                rows={data.claims.top_procedures.map((p) => ({ ...p, label: p.description }))}
              />
            </Card>

            <Card
              title="Top diagnoses by cost"
              description="Allowed cost by each claim's primary diagnosis"
            >
              <CostTable
                codeLabel="Diagnosis"
                rows={data.claims.top_diagnoses.map((d) => ({ ...d, label: d.title }))}
              />
            </Card>
          </div>

          <h2 className="text-xl font-bold text-slate-900">Answer speed and model fallbacks</h2>

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Median answer time" value={formatLatency(data.chat.latency.p50_ms)} />
            <Stat label="95th percentile" value={formatLatency(data.chat.latency.p95_ms)} />
            <Stat
              label="Fallback answers"
              value={formatPercentage(data.chat.model_fallbacks.fallback_rate)}
              note={`${data.chat.model_fallbacks.fallback_messages} of ${data.chat.model_fallbacks.llm_messages} answered by a backup to ${data.chat.model_fallbacks.primary ?? 'the primary'}`}
            />
            <Stat label="Answers timed" value={data.chat.latency.answers} />
          </div>

          <div className="grid gap-5 lg:grid-cols-2">
            <Card title="Median answer time by day" description="Answered messages, milliseconds">
              {data.chat.latency.by_day.length === 0 ? (
                <Empty />
              ) : (
                <div className="mt-4 h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={data.chat.latency.by_day}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="day" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} width={50} />
                      <Tooltip />
                      <Line
                        type="monotone"
                        dataKey="p50_ms"
                        name="Median ms"
                        stroke="#0f766e"
                        strokeWidth={2}
                        dot={{ r: 3 }}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              )}
            </Card>

            <AnalyticsChart
              title="Main model providers used"
              description="Messages that used each provider in the main fallback chain"
              data={toChartData(data.chat.model_fallbacks.by_provider)}
              variant="donut"
            />
          </div>
        </>
      )}
    </section>
  )
}
