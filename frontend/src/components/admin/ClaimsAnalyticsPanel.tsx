import { useEffect, useState } from 'react'
import { motion } from 'motion/react'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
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
import { ChartCard, EmptyChart, ErrorBox, LoadingTiles, MetricTile, SectionHeading } from './ui'
import { AXIS, SERIES, TOOLTIP_ITEM, chartMotion } from '../../lib/theme'

interface CostRow {
  code: string
  label: string | null
  claims: number
  allowed: number
}

function CostTable({ rows, codeLabel }: { rows: CostRow[]; codeLabel: string }) {
  if (rows.length === 0) return <EmptyChart />
  const max = Math.max(...rows.map((r) => r.allowed), 1)
  return (
    <table className="mt-4 w-full text-sm">
      <thead>
        <tr className="text-left">
          <th className="eyebrow pb-2 !text-[0.6rem] font-semibold">{codeLabel}</th>
          <th className="eyebrow pb-2 text-right !text-[0.6rem] font-semibold">Claims</th>
          <th className="eyebrow pb-2 text-right !text-[0.6rem] font-semibold">Allowed cost</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r, index) => (
          <tr
            key={r.code}
            className="border-t border-white/[0.05] align-top transition-colors hover:bg-white/[0.02]"
          >
            <td className="py-2.5 pr-3">
              <span className="rounded-md border border-tide-300/25 bg-tide-400/10 px-1.5 py-0.5 font-mono text-[0.7rem] font-semibold text-tide-200">
                {r.code}
              </span>
              {r.label && <span className="ml-2 text-ink-200">{r.label}</span>}
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/[0.05]">
                <motion.div
                  className="h-full rounded-full bg-gradient-to-r from-tide-600 to-tide-300"
                  initial={{ width: 0 }}
                  whileInView={{ width: `${(r.allowed / max) * 100}%` }}
                  viewport={{ once: true }}
                  transition={{ delay: index * 0.06, duration: 0.9, ease: [0.16, 1, 0.3, 1] }}
                />
              </div>
            </td>
            <td className="py-2.5 text-right font-mono text-ink-300">{r.claims}</td>
            <td className="py-2.5 text-right font-mono font-semibold text-ink-50">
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

  const motionProps = chartMotion()

  return (
    <section className="space-y-6" aria-labelledby="analytics-heading">
      <SectionHeading
        id="analytics-heading"
        eyebrow="Utilization"
        title="Claims and utilization analytics"
        description="Cost, denials and prior-authorization turnaround from the synthetic claims tables."
      />

      {error && <ErrorBox>{error}</ErrorBox>}

      {!data && !error && <LoadingTiles label="Loading analytics..." />}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <MetricTile
              index={0}
              label="Total allowed cost"
              value={formatMoney(data.claims.total_allowed)}
            />
            <MetricTile
              index={1}
              label="PA requests"
              value={data.prior_auth.total}
              note={`${data.prior_auth.decided} decided, ${data.prior_auth.open} open`}
            />
            <MetricTile
              index={2}
              label="PA turnaround (median)"
              value={formatDays(data.prior_auth.median_days)}
              note={`Average ${formatDays(data.prior_auth.avg_days)}, longest ${formatDays(data.prior_auth.max_days)}`}
            />
            <MetricTile
              index={3}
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
            <ChartCard title="Claims and cost by month" description="By date of service">
              {data.claims.by_month.length === 0 ? (
                <EmptyChart />
              ) : (
                <>
                  <div className="mt-4 h-56">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={data.claims.by_month} margin={{ top: 5, right: 5 }}>
                        <CartesianGrid strokeDasharray="3 6" vertical={false} stroke={AXIS.grid} />
                        <XAxis dataKey="month" tick={AXIS.tick} axisLine={false} tickLine={false} />
                        <YAxis tick={AXIS.tick} width={60} axisLine={false} tickLine={false} />
                        <Tooltip cursor={AXIS.cursor} itemStyle={TOOLTIP_ITEM} />
                        <Legend iconType="circle" iconSize={8} itemSorter={null} />
                        <Bar
                          dataKey="plan_paid"
                          name="Plan paid ($)"
                          stackId="cost"
                          fill={SERIES[0]}
                          stroke="#141415"
                          strokeWidth={1}
                          maxBarSize={40}
                          {...motionProps}
                        />
                        <Bar
                          dataKey="member_paid"
                          name="Member paid ($)"
                          stackId="cost"
                          fill={SERIES[1]}
                          stroke="#141415"
                          strokeWidth={1}
                          radius={[4, 4, 0, 0]}
                          maxBarSize={40}
                          {...motionProps}
                        />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                  <p className="eyebrow mt-3 !text-[0.58rem]">Claims per month</p>
                  <div className="mt-1 h-20">
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={data.claims.by_month} margin={{ top: 4, right: 5 }}>
                        <defs>
                          <linearGradient id="claims-fill" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0" stopColor={SERIES[2]} stopOpacity={0.35} />
                            <stop offset="1" stopColor={SERIES[2]} stopOpacity={0} />
                          </linearGradient>
                        </defs>
                        <XAxis dataKey="month" hide />
                        <YAxis
                          allowDecimals={false}
                          tick={AXIS.tick}
                          width={60}
                          axisLine={false}
                          tickLine={false}
                        />
                        <Tooltip cursor={AXIS.lineCursor} itemStyle={TOOLTIP_ITEM} />
                        <Area
                          type="monotone"
                          dataKey="claims"
                          name="Claims"
                          stroke={SERIES[2]}
                          strokeWidth={2}
                          fill="url(#claims-fill)"
                          {...motionProps}
                        />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                </>
              )}
            </ChartCard>

            <ChartCard
              title="Denial rate by reason"
              description="Denied claims per reason, as a share of all claims"
            >
              {data.claims.denials_by_reason.length === 0 ? (
                <EmptyChart />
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
                      <defs>
                        <linearGradient id="denial-fill" x1="0" y1="0" x2="1" y2="0">
                          <stop offset="0" stopColor={SERIES[1]} stopOpacity={0.55} />
                          <stop offset="1" stopColor={SERIES[1]} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 6" horizontal={false} stroke={AXIS.grid} />
                      <XAxis
                        type="number"
                        unit="%"
                        tick={AXIS.tick}
                        axisLine={false}
                        tickLine={false}
                      />
                      <YAxis
                        type="category"
                        dataKey="name"
                        tick={AXIS.tick}
                        width={120}
                        axisLine={false}
                        tickLine={false}
                      />
                      <Tooltip
                        cursor={AXIS.cursor}
                        itemStyle={TOOLTIP_ITEM}
                        formatter={(value) => [`${String(value)}%`, 'Denial rate']}
                        labelFormatter={(label) => {
                          const row = data.claims.denials_by_reason.find(
                            (d) => d.code.replaceAll('_', ' ') === label,
                          )
                          return row?.reason ? `${String(label)}: ${row.reason}` : String(label)
                        }}
                      />
                      <Bar
                        dataKey="rate"
                        fill="url(#denial-fill)"
                        radius={[0, 4, 4, 0]}
                        maxBarSize={26}
                        {...motionProps}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </ChartCard>

            <ChartCard
              title="Top procedures by cost"
              description="Total allowed cost per procedure code"
            >
              <CostTable
                codeLabel="Procedure"
                rows={data.claims.top_procedures.map((p) => ({ ...p, label: p.description }))}
              />
            </ChartCard>

            <ChartCard
              title="Top diagnoses by cost"
              description="Allowed cost by each claim's primary diagnosis"
            >
              <CostTable
                codeLabel="Diagnosis"
                rows={data.claims.top_diagnoses.map((d) => ({ ...d, label: d.title }))}
              />
            </ChartCard>
          </div>

          <SectionHeading
            level={3}
            eyebrow="Performance"
            title="Answer speed and model fallbacks"
          />

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <MetricTile
              index={0}
              label="Median answer time"
              value={formatLatency(data.chat.latency.p50_ms)}
            />
            <MetricTile
              index={1}
              label="95th percentile"
              value={formatLatency(data.chat.latency.p95_ms)}
            />
            <MetricTile
              index={2}
              label="Fallback answers"
              value={formatPercentage(data.chat.model_fallbacks.fallback_rate)}
              note={`${data.chat.model_fallbacks.fallback_messages} of ${data.chat.model_fallbacks.llm_messages} answered by a backup to ${data.chat.model_fallbacks.primary ?? 'the primary'}`}
            />
            <MetricTile index={3} label="Answers timed" value={data.chat.latency.answers} />
          </div>

          <div className="grid gap-5 lg:grid-cols-2">
            <ChartCard
              title="Median answer time by day"
              description="Answered messages, milliseconds"
            >
              {data.chat.latency.by_day.length === 0 ? (
                <EmptyChart />
              ) : (
                <div className="mt-4 h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={data.chat.latency.by_day} margin={{ top: 10, right: 10 }}>
                      <defs>
                        <linearGradient id="latency-fill" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0" stopColor="#35d08a" stopOpacity={0.35} />
                          <stop offset="1" stopColor="#35d08a" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 6" vertical={false} stroke={AXIS.grid} />
                      <XAxis dataKey="day" tick={AXIS.tick} axisLine={false} tickLine={false} />
                      <YAxis tick={AXIS.tick} width={50} axisLine={false} tickLine={false} />
                      <Tooltip cursor={AXIS.lineCursor} itemStyle={TOOLTIP_ITEM} />
                      <Area
                        type="monotone"
                        dataKey="p50_ms"
                        name="Median ms"
                        stroke="#35d08a"
                        strokeWidth={2}
                        fill="url(#latency-fill)"
                        dot={{ r: 4, strokeWidth: 2, stroke: '#141415', fill: '#35d08a' }}
                        activeDot={{ r: 6, strokeWidth: 2, stroke: '#141415' }}
                        {...motionProps}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}
            </ChartCard>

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
