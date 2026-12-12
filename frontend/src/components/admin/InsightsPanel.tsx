import { useEffect, useState } from 'react'
import {
  MessageSquare,
  ShieldCheck,
  ShieldAlert,
  Timer,
  RefreshCw,
  FileText,
  Headphones,
} from 'lucide-react'
import { getInsights, toChartData, formatPercentage, formatLatency } from '../../lib/admin'
import type { InsightsResponse } from '../../types/admin'
import AnalyticsChart from './AnalyticsChart'
import { ErrorBox, LoadingTiles, MetricTile, SectionHeading } from './ui'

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

        setError(err instanceof Error ? err.message : 'Unable to load analytics.')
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
      <SectionHeading
        eyebrow="Overview"
        title="System insights"
        description="Live usage, security and claims analytics."
      >
        <div className="flex items-center gap-3">
          {updatedAt && (
            <p className="font-mono text-[0.68rem] text-ink-500">Last updated: {updatedAt}</p>
          )}
          <button
            type="button"
            disabled={loading}
            onClick={refresh}
            className="btn-ghost px-4 py-2.5 text-sm"
          >
            <RefreshCw size={16} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
            Refresh analytics
          </button>
        </div>
      </SectionHeading>

      {error && <ErrorBox>{error}</ErrorBox>}

      {loading && !data && <LoadingTiles label="Loading system analytics..." />}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <MetricTile
              index={0}
              label="Total conversations"
              value={data.chat.conversations}
              icon={MessageSquare}
              note="Recorded member conversations"
            />

            <MetricTile
              index={1}
              label="Containment rate"
              value={formatPercentage(data.chat.containment_rate)}
              icon={ShieldCheck}
              note="Conversations without human handoff"
            />

            <MetricTile
              index={2}
              label="Blocked attempts"
              value={data.chat.blocked_attempts}
              icon={ShieldAlert}
              note="Inputs blocked by security controls"
            />

            <MetricTile
              index={3}
              label="Average answer latency"
              value={formatLatency(data.chat.avg_answer_ms)}
              icon={Timer}
              note="Average latency of answered messages"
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

          <SectionHeading level={3} eyebrow="Claims" title="Claims and escalation overview" />

          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <MetricTile index={0} label="Total claims" value={data.claims.total} icon={FileText} />

            <MetricTile
              index={1}
              label="Denied claims"
              value={data.claims.denied}
              icon={ShieldAlert}
            />

            <MetricTile
              index={2}
              label="Claim denial rate"
              value={formatPercentage(data.claims.denial_rate)}
              icon={FileText}
            />

            <MetricTile
              index={3}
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
