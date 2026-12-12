import { useEffect, useState } from 'react'
import {
  CartesianGrid,
  Area,
  AreaChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { getSentiment } from '../../lib/admin'
import type { SentimentOverview } from '../../types/admin'
import AnalyticsChart from './AnalyticsChart'
import { ChartCard, EmptyChart, ErrorBox, LoadingTiles, MetricTile, SectionHeading } from './ui'
import { AXIS, STATUS, TOOLTIP_ITEM, chartMotion } from '../../lib/theme'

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

  const motion = chartMotion()

  return (
    <section className="space-y-5" aria-labelledby="sentiment-heading">
      <SectionHeading
        id="sentiment-heading"
        eyebrow="Emotion model"
        title="Member sentiment"
        description="Frustration scored by the local emotion model on every member message."
      />

      {error && <ErrorBox>{error}</ErrorBox>}

      {!data && !error && <LoadingTiles label="Loading sentiment..." />}

      {data && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <MetricTile index={0} label="Scored messages" value={data.scored_messages} />
            <MetricTile
              index={1}
              label="Average frustration"
              value={
                data.avg_frustration === null ? 'Not available' : data.avg_frustration.toFixed(2)
              }
            />
            <MetricTile
              index={2}
              label="Frustrated conversations"
              value={data.conversations_by_mood.frustrated}
            />
            <MetricTile
              index={3}
              label="Handoffs for frustration"
              value={data.frustration_handoffs}
            />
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

            <ChartCard
              title="Average frustration by day"
              description="Mean score of member messages, 0 to 1"
            >
              {data.by_day.length === 0 ? (
                <EmptyChart text="No scored messages yet." />
              ) : (
                <div className="mt-4 h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={data.by_day} margin={{ top: 10, right: 10 }}>
                      <defs>
                        <linearGradient id="frustration-fill" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="0" stopColor={STATUS.warn} stopOpacity={0.35} />
                          <stop offset="1" stopColor={STATUS.warn} stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 6" vertical={false} stroke={AXIS.grid} />
                      <XAxis dataKey="day" tick={AXIS.tick} axisLine={false} tickLine={false} />
                      <YAxis
                        domain={[0, 1]}
                        tick={AXIS.tick}
                        axisLine={false}
                        tickLine={false}
                        width={32}
                      />
                      <ReferenceLine
                        y={0.6}
                        stroke={STATUS.bad}
                        strokeDasharray="4 4"
                        strokeOpacity={0.6}
                        label={{
                          value: 'Frustrated',
                          position: 'insideTopRight',
                          fill: '#ffb38f',
                          fontSize: 10,
                        }}
                      />
                      <Tooltip cursor={AXIS.lineCursor} itemStyle={TOOLTIP_ITEM} />
                      <Area
                        type="monotone"
                        dataKey="avg_frustration"
                        name="Average frustration"
                        stroke={STATUS.warn}
                        strokeWidth={2}
                        fill="url(#frustration-fill)"
                        dot={{ r: 4, strokeWidth: 2, stroke: '#141415', fill: STATUS.warn }}
                        activeDot={{ r: 6, strokeWidth: 2, stroke: '#141415' }}
                        {...motion}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              )}
            </ChartCard>
          </div>
        </>
      )}
    </section>
  )
}
