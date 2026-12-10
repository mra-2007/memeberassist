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

interface AnalyticsChartProps {
  title: string
  description?: string
  data: ChartData[]
  variant?: 'bar' | 'donut'
}

const COLORS = [
  '#0f766e',
  '#14b8a6',
  '#0284c7',
  '#6366f1',
  '#d97706',
  '#e11d48',
  '#64748b',
]

export default function AnalyticsChart({
  title,
  description,
  data,
  variant = 'bar',
}: AnalyticsChartProps) {
  const total = data.reduce(
    (sum, item) => sum + item.value,
    0,
  )

  return (
    <section className="min-w-0 rounded-2xl border border-slate-200 bg-white p-5">

      <h3 className="font-bold text-slate-900">
        {title}
      </h3>

      {description && (
        <p className="mt-1 text-xs text-slate-500">
          {description}
        </p>
      )}

      {data.length === 0 || total === 0 ? (
        <div className="flex h-64 items-center justify-center text-sm text-slate-500">
          No activity recorded yet.
        </div>
      ) : (
        <>
          <div className="mt-5 h-72 w-full">

            <ResponsiveContainer width="100%" height="100%">

              {variant === 'donut' ? (
                <PieChart>
                  <Pie
                    data={data}
                    dataKey="value"
                    nameKey="name"
                    innerRadius="45%"
                    outerRadius="75%"
                    paddingAngle={3}
                  >
                    {data.map((item, index) => (
                      <Cell
                        key={item.name}
                        fill={COLORS[index % COLORS.length] ?? '#0f766e'}
                      />
                    ))}
                  </Pie>

                  <Tooltip />
                  <Legend />
                </PieChart>
              ) : (
                <BarChart
                  data={data}
                  margin={{
                    top: 10,
                    right: 10,
                    bottom: 45,
                    left: 0,
                  }}
                >
                  <CartesianGrid
                    strokeDasharray="3 3"
                    vertical={false}
                    stroke="#e2e8f0"
                  />

                  <XAxis
                    dataKey="name"
                    tick={{ fontSize: 10 }}
                    angle={-25}
                    textAnchor="end"
                    interval={0}
                    height={60}
                  />

                  <YAxis
                    allowDecimals={false}
                    tick={{ fontSize: 11 }}
                    width={35}
                  />

                  <Tooltip />

                  <Bar
                    dataKey="value"
                    name="Count"
                    fill="#0f766e"
                    radius={[6, 6, 0, 0]}
                    maxBarSize={48}
                  />
                </BarChart>
              )}

            </ResponsiveContainer>

          </div>

          <details className="mt-3 border-t border-slate-100 pt-3">
            <summary className="cursor-pointer text-xs font-semibold text-teal-800">
              View exact values
            </summary>

            <dl className="mt-3 space-y-2">
              {data.map((item) => (
                <div
                  key={item.name}
                  className="flex justify-between gap-4 text-sm"
                >
                  <dt className="text-slate-600">
                    {item.name}
                  </dt>

                  <dd className="font-semibold text-slate-900">
                    {item.value}
                  </dd>
                </div>
              ))}
            </dl>
          </details>
        </>
      )}

    </section>
  )
}
