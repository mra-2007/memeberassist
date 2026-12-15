import { useEffect, useId, useState } from 'react'
import type { FormEvent } from 'react'
import { Sparkles } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import {
  askAnalytics,
  defaultValues,
  errorMessage,
  formatCell,
  getTemplates,
  humanize,
  paramLabel,
  paramOptions,
  runReport,
} from '../lib/analytics'
import { AXIS, SERIES, TOOLTIP_ITEM, chartMotion } from '../lib/theme'
import type { AskResponse, ReportResult, ReportTemplate } from '../types/analytics'
import { ChartCard, EmptyChart, ErrorBox, SectionHeading } from '../components/admin/ui'

/** One bar per row: the template names which column labels and which measures. */
function ReportChart({ report }: { report: ReportResult }) {
  const motion = chartMotion()
  const gradientId = useId().replaceAll(':', '')
  const valueColumn = report.columns.find((c) => c.key === report.chart.value)
  const kind = valueColumn?.kind ?? 'number'
  const data = report.rows
    .filter((row) => row[report.chart.value] !== null)
    .map((row) => ({
      name: humanize(String(row[report.chart.label] ?? '')),
      value: Number(row[report.chart.value]),
    }))

  if (data.length === 0) return <EmptyChart text="No rows for this period." />

  const summary = data
    .slice(0, 5)
    .map((d) => `${d.name}: ${formatCell(d.value, kind)}`)
    .join('; ')

  return (
    <div
      className="mt-5 h-64 w-full"
      role="img"
      aria-label={`${report.title}, ${valueColumn?.label ?? 'value'} by group. ${summary}`}
    >
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 10, right: 10, bottom: 0, left: 0 }}>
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
            height={64}
            axisLine={false}
            tickLine={false}
          />
          <YAxis
            tick={AXIS.tick}
            width={56}
            axisLine={false}
            tickLine={false}
            tickFormatter={(v: number) =>
              kind === 'money'
                ? `$${Math.round(v).toLocaleString('en-US')}`
                : kind === 'percent'
                  ? `${(v * 100).toFixed(1)}%`
                  : String(v)
            }
          />
          <Tooltip
            cursor={AXIS.cursor}
            itemStyle={TOOLTIP_ITEM}
            formatter={(v) => [formatCell(Number(v), kind), valueColumn?.label ?? 'Value']}
          />
          <Bar
            dataKey="value"
            name={valueColumn?.label ?? 'Value'}
            fill={`url(#${gradientId})`}
            radius={[4, 4, 0, 0]}
            maxBarSize={44}
            {...motion}
          />
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

function ReportTable({ report }: { report: ReportResult }) {
  return (
    <details className="mt-3 border-t border-white/[0.06] pt-3">
      <summary className="cursor-pointer text-xs font-semibold text-tide-300 transition hover:text-tide-200">
        View exact values
      </summary>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="sr-only">{report.title}</caption>
          <thead>
            <tr className="text-left">
              {report.columns.map((c) => (
                <th
                  key={c.key}
                  scope="col"
                  className={`eyebrow pb-2 font-semibold ${c.kind === 'text' ? '' : 'text-right'}`}
                >
                  {c.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {report.rows.map((row, i) => (
              <tr key={i} className="border-t border-white/[0.05]">
                {report.columns.map((c) => (
                  <td
                    key={c.key}
                    className={`py-2 pr-3 ${c.kind === 'text' ? 'text-ink-200' : 'text-right tabular-nums font-semibold text-ink-50'}`}
                  >
                    {formatCell(row[c.key] ?? null, c.kind)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  )
}

/** A report with its own filter row; re-runs the fixed template on each change. */
function ReportCard({ template }: { template: ReportTemplate }) {
  const [values, setValues] = useState(() => defaultValues(template.params))
  const [report, setReport] = useState<ReportResult | null>(null)
  const [error, setError] = useState<string | null>(null)
  const baseId = useId()

  useEffect(() => {
    const controller = new AbortController()
    runReport(template.id, values, controller.signal)
      .then((r) => {
        setReport(r)
        setError(null)
      })
      .catch((e: unknown) => {
        if (!controller.signal.aborted) {
          setError(errorMessage(e, 'This report failed to load. Try again.'))
        }
      })
    return () => controller.abort()
  }, [template.id, values])

  return (
    <ChartCard title={template.title} description={template.description}>
      <div className="mt-4 flex flex-wrap gap-3">
        {template.params.map((param) => {
          const id = `${baseId}-${param.name}`
          return (
            <div key={param.name} className="flex flex-col gap-1">
              <label htmlFor={id} className="eyebrow">
                {paramLabel(param.name)}
              </label>
              <select
                id={id}
                value={String(values[param.name])}
                title={param.description}
                onChange={(e) => setValues((v) => ({ ...v, [param.name]: e.target.value }))}
                className="rounded-lg border border-white/[0.1] bg-abyss-900/80 px-2.5 py-1.5 text-sm text-ink-100 focus:border-tide-300/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-tide-300/40"
              >
                {paramOptions(param).map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </div>
          )
        })}
      </div>
      {error && (
        <div className="mt-4">
          <ErrorBox>{error}</ErrorBox>
        </div>
      )}
      {!error && !report && (
        <div role="status" className="skeleton mt-5 h-64 !rounded-xl">
          <span className="sr-only">Loading {template.title}</span>
        </div>
      )}
      {report && (
        <>
          <ReportChart report={report} />
          <ReportTable report={report} />
        </>
      )}
    </ChartCard>
  )
}

/** "Ask a question": a model picks one fixed report; it never writes SQL. */
function AskPanel() {
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState(false)
  const [answer, setAnswer] = useState<AskResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const inputId = useId()
  const hintId = useId()

  async function submit(event: FormEvent) {
    event.preventDefault()
    const text = question.trim()
    if (!text || busy) return
    setBusy(true)
    setError(null)
    setAnswer(null)
    try {
      setAnswer(await askAnalytics(text))
    } catch (e: unknown) {
      setError(errorMessage(e, 'Something went wrong. Pick a report below instead.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-labelledby={`${inputId}-heading`} className="panel p-5">
      <h3
        id={`${inputId}-heading`}
        className="display flex items-center gap-2 font-semibold text-ink-50"
      >
        <Sparkles size={17} className="text-tide-300" aria-hidden="true" />
        Ask a question
      </h3>
      <p id={hintId} className="mt-1 text-xs text-ink-400">
        The AI picks one of the fixed reports below and its settings. It never writes SQL and never
        sees member data.
      </p>
      <form onSubmit={(e) => void submit(e)} className="mt-4 flex flex-wrap gap-3">
        <label htmlFor={inputId} className="sr-only">
          Analytics question
        </label>
        <input
          id={inputId}
          value={question}
          maxLength={400}
          aria-describedby={hintId}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="e.g. Which services cost the plan the most this year?"
          className="min-w-0 flex-1 rounded-xl border border-white/[0.1] bg-abyss-900/80 px-4 py-2.5 text-sm text-ink-100 placeholder:text-ink-400 focus:border-tide-300/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-tide-300/40"
        />
        <button
          type="submit"
          disabled={busy || !question.trim()}
          className="rounded-xl border border-tide-300/35 bg-tide-400/15 px-5 py-2.5 text-sm font-semibold text-tide-100 transition hover:bg-tide-400/25 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busy ? 'Choosing a report…' : 'Ask'}
        </button>
      </form>
      <div aria-live="polite" className="mt-4">
        {error && <ErrorBox>{error}</ErrorBox>}
        {answer && !answer.matched && (
          <p className="text-sm text-ink-300">
            No report fits that question: {answer.reason}{' '}
            <span className="text-ink-400">(chosen by {answer.chosen_by})</span>
          </p>
        )}
        {answer?.matched && (
          <div>
            <p className="text-sm text-ink-300">
              Showing <strong className="text-ink-50">{answer.report.title}</strong> with{' '}
              {Object.entries(answer.report.values)
                .map(([k, v]) => `${paramLabel(k).toLowerCase()} ${humanize(String(v))}`)
                .join(', ')}
              . <span className="text-ink-400">Chosen by {answer.chosen_by}.</span>
            </p>
            <ReportChart report={answer.report} />
            <ReportTable report={answer.report} />
          </div>
        )}
      </div>
    </section>
  )
}

/** Staff analytics: aggregate-only reports for admins (synthetic demo data). */
export default function Analytics() {
  const [templates, setTemplates] = useState<ReportTemplate[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    getTemplates(controller.signal)
      .then((r) => setTemplates(r.templates))
      .catch((e: unknown) => {
        if (!controller.signal.aborted) {
          setError(errorMessage(e, 'Reports failed to load. Try again.'))
        }
      })
    return () => controller.abort()
  }, [])

  return (
    <div className="space-y-6">
      <SectionHeading
        eyebrow="Synthetic demo data · aggregates only"
        title="Staff analytics"
        description="Fixed, reviewed SQL reports. No member, claim or provider identifiers are returned."
      />
      <AskPanel />
      {error && <ErrorBox>{error}</ErrorBox>}
      {!templates && !error && (
        <div role="status" className="grid gap-5 lg:grid-cols-2">
          <span className="sr-only">Loading reports</span>
          <div className="skeleton h-80 !rounded-[1.25rem]" aria-hidden="true" />
          <div className="skeleton h-80 !rounded-[1.25rem]" aria-hidden="true" />
        </div>
      )}
      {templates && (
        <div className="grid gap-5 lg:grid-cols-2">
          {templates.map((t) => (
            <ReportCard key={t.id} template={t} />
          ))}
        </div>
      )}
    </div>
  )
}
