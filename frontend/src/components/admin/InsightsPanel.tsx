import { useEffect, useState } from 'react'
import {
  MessageSquare,
  ShieldCheck,
  ShieldAlert,
  Timer,
  RefreshCw,
  LoaderCircle,
  AlertCircle,
  FileText,
  Headphones,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import {
  getInsights,
  toChartData,
  formatPercentage,
  formatLatency,
} from '../../lib/admin'
import type { InsightsResponse } from '../../types/admin'
import AnalyticsChart from './AnalyticsChart'

interface MetricCardProps {
  label: string
  value: number | string
  icon: LucideIcon
  description?: string
}

function MetricCard({
  label,
  value,
  icon: Icon,
  description,
}: MetricCardProps) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5">

      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-semibold text-slate-500">
          {label}
        </p>

        <div className="rounded-xl bg-teal-50 p-2 text-teal-700">
          <Icon size={19} />
        </div>
      </div>

      <p className="mt-3 text-2xl font-bold text-slate-900">
        {value}
      </p>

      {description && (
        <p className="mt-2 text-xs text-slate-500">
          {description}
        </p>
      )}

    </div>
  )
}

export default function InsightsPanel() {
  const [data, setData] = useState<InsightsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)
  const [updatedAt, setUpdatedAt] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()

    getInsights(controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return

        setData(result)
        setError(null)
        setUpdatedAt(new Date().toLocaleTimeString())
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return

        setError(
          err instanceof Error
            ? err.message
            : 'Unable to load analytics.',
        )
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      })

    return () => controller.abort()
  }, [refreshKey])

  function refresh() {
    setLoading(true)
    setError(null)
    setRefreshKey((value) => value + 1)
  }

  return (
    <section className="space-y-6">

      <div className="flex flex-wrap items-center justify-between gap-4">

        <div>
          <h2 className="text-2xl font-bold text-slate-900">
            System insights
          </h2>

          <p className="mt-1 text-sm text-slate-500">
            Live usage, security and claims analytics.
          </p>

          {updatedAt && (
            <p className="mt-1 text-xs text-slate-400">
              Last updated: {updatedAt}
            </p>
          )}
        </div>

        <button
          type="button"
          disabled={loading}
          onClick={refresh}
          className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-teal-800 hover:bg-teal-50 disabled:opacity-50"
        >
          <RefreshCw
            size={17}
            className={loading ? 'animate-spin' : ''}
          />
          Refresh analytics
        </button>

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

      {loading && !data && (
        <div
          role="status"
          className="flex items-center justify-center gap-3 rounded-2xl border border-slate-200 bg-white p-16 text-slate-500"
        >
          <LoaderCircle className="animate-spin text-teal-700" />
          Loading system analytics...
        </div>
      )}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">

            <MetricCard
              label="Total conversations"
              value={data.chat.conversations}
              icon={MessageSquare}
              description="Recorded member conversations"
            />

            <MetricCard
              label="Containment rate"
              value={formatPercentage(data.chat.containment_rate)}
              icon={ShieldCheck}
              description="Conversations without human handoff"
            />

            <MetricCard
              label="Blocked attempts"
              value={data.chat.blocked_attempts}
              icon={ShieldAlert}
              description="Inputs blocked by security controls"
            />

            <MetricCard
              label="Average answer latency"
              value={formatLatency(data.chat.avg_answer_ms)}
              icon={Timer}
              description="Average latency of answered messages"
            />

          </div>

          <div className="grid gap-5 lg:grid-cols-2">

            <AnalyticsChart
              title="Questions by intent"
              description="Types of questions submitted by users"
              data={toChartData(data.chat.questions_by_intent)}
            />

            <AnalyticsChart
              title="Answers by path"
              description="How the gateway handled responses"
              data={toChartData(data.chat.answers_by_path)}
              variant="donut"
            />

            <AnalyticsChart
              title="Handoff reasons"
              description="Triggers for escalation to human support"
              data={toChartData(data.chat.handoffs_by_trigger)}
            />

            <AnalyticsChart
              title="User feedback"
              description="Positive and negative response ratings"
              data={[
                {
                  name: 'Positive',
                  value: data.chat.feedback.up,
                },
                {
                  name: 'Negative',
                  value: data.chat.feedback.down,
                },
              ]}
              variant="donut"
            />

            <AnalyticsChart
              title="AI models used"
              description="Recorded model usage for assistant messages"
              data={toChartData(data.chat.models_used)}
            />

            <AnalyticsChart
              title="Claim status"
              description="Distribution of synthetic claims by status"
              data={toChartData(data.claims.by_status)}
              variant="donut"
            />

          </div>

          <h2 className="text-xl font-bold text-slate-900">
            Claims and escalation overview
          </h2>

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">

            <MetricCard
              label="Total claims"
              value={data.claims.total}
              icon={FileText}
            />

            <MetricCard
              label="Denied claims"
              value={data.claims.denied}
              icon={ShieldAlert}
            />

            <MetricCard
              label="Claim denial rate"
              value={formatPercentage(data.claims.denial_rate)}
              icon={FileText}
            />

            <MetricCard
              label="Human handoffs"
              value={data.chat.handed_off}
              icon={Headphones}
            />

          </div>

          <AnalyticsChart
            title="Claim denial reasons"
            description="Denial codes recorded in the synthetic claims dataset"
            data={toChartData(data.claims.denials_by_reason)}
          />

        </>
      )}

    </section>
  )
}
