import { useId } from 'react'
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  PieChart,
  Pie,
  Cell,
  Legend,
} from 'recharts'
import type { ChartData } from '../../types/admin'
import { AXIS, OTHER, SERIES, TOOLTIP_ITEM, chartMotion } from '../../lib/theme'
import { ChartCard, EmptyChart } from './ui'

interface AnalyticsChartProps {
  title: string
  description?: string
  data: ChartData[]
  variant?: 'bar' | 'donut'
}

/**
 * A donut never shows more than four colours: the rest fold into "Other" so
 * every slice stays distinguishable. The exact-values list keeps every row.
 */
function foldForDonut(data: ChartData[]): ChartData[] {
  if (data.length <= SERIES.length) return data
  const sorted = [...data].sort((a, b) => b.value - a.value)
  const head = sorted.slice(0, SERIES.length)
  const rest = sorted.slice(SERIES.length).reduce((sum, item) => sum + item.value, 0)
  return [...head, { name: 'Other', value: rest }]
}

export default function AnalyticsChart({
  title,
  description,
  data,
  variant = 'bar',
}: AnalyticsChartProps) {
  const total = data.reduce((sum, item) => sum + item.value, 0)
  const gradientId = useId().replaceAll(':', '')
  const motion = chartMotion()
  const slices = foldForDonut(data)

  return (
    <ChartCard title={title} {...(description ? { description } : {})}>
      {data.length === 0 || total === 0 ? (
        <EmptyChart />
      ) : (
        <>
          <div className="relative mt-5 h-64 w-full">
            {variant === 'donut' && (
              <div className="pointer-events-none absolute inset-x-0 top-[38%] -translate-y-1/2 text-center">
                <p className="display text-2xl font-bold text-ink-50">{total.toLocaleString()}</p>
                <p className="eyebrow !text-[0.58rem]">Total</p>
              </div>
            )}
            <ResponsiveContainer width="100%" height="100%">
              {variant === 'donut' ? (
                <PieChart>
                  <Pie
                    data={slices}
                    dataKey="value"
                    nameKey="name"
                    cy="42%"
                    innerRadius="56%"
                    outerRadius="80%"
                    paddingAngle={2}
                    cornerRadius={4}
                    stroke="#141415"
                    strokeWidth={2}
                    {...motion}
                  >
                    {slices.map((item, index) => (
                      <Cell
                        key={item.name}
                        fill={item.name === 'Other' ? OTHER : (SERIES[index] ?? OTHER)}
                      />
                    ))}
                  </Pie>

                  <Tooltip itemStyle={TOOLTIP_ITEM} />
                  <Legend iconType="circle" iconSize={8} itemSorter={null} />
                </PieChart>
              ) : (
                <BarChart
                  data={data}
                  margin={{
                    top: 10,
                    right: 10,
                    bottom: 0,
                    left: 0,
                  }}
                >
                  <defs>
                    <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0" stopColor="#35d08a" />
                      <stop offset="1" stopColor={SERIES[0]} stopOpacity={0.55} />
                    </linearGradient>
                  </defs>

                  <CartesianGrid strokeDasharray="3 6" vertical={false} stroke={AXIS.grid} />

                  <XAxis
                    dataKey="name"
                    tick={{ ...AXIS.tick, fontSize: 10 }}
                    angle={-25}
                    textAnchor="end"
                    interval={0}
                    height={60}
                    axisLine={false}
                    tickLine={false}
                  />

                  <YAxis
                    allowDecimals={false}
                    tick={AXIS.tick}
                    width={35}
                    axisLine={false}
                    tickLine={false}
                  />

                  <Tooltip cursor={AXIS.cursor} itemStyle={TOOLTIP_ITEM} />

                  <Bar
                    dataKey="value"
                    name="Count"
                    fill={`url(#${gradientId})`}
                    radius={[4, 4, 0, 0]}
                    maxBarSize={44}
                    {...motion}
                  />
                </BarChart>
              )}
            </ResponsiveContainer>
          </div>

          <details className="group mt-3 border-t border-white/[0.06] pt-3">
            <summary className="cursor-pointer text-xs font-semibold text-tide-300 transition hover:text-tide-200">
              View exact values
            </summary>

            <dl className="mt-3 space-y-1.5">
              {data.map((item) => (
                <div key={item.name} className="flex justify-between gap-4 text-sm">
                  <dt className="capitalize text-ink-300">{item.name}</dt>

                  <dd className="font-mono font-semibold text-ink-50">{item.value}</dd>
                </div>
              ))}
            </dl>
          </details>
        </>
      )}
    </ChartCard>
  )
}
