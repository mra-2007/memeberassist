import { useEffect, useState } from 'react'
import { motion } from 'motion/react'
import {
  CheckCircle2,
  CircleDashed,
  ExternalLink,
  GitBranch,
  Link2,
  RefreshCw,
  ShieldCheck,
  ScanEye,
  XCircle,
} from 'lucide-react'
import { apiGet } from '../../lib/api'
import { ChartCard, ErrorBox, LoadingTiles, MetricTile, SectionHeading } from './ui'

interface EvalMetric {
  key: string
  label: string
  target: string
  measured: boolean
  value: number | null
  detail: string | null
  met: boolean | null
  run: { file: string; label: string; timestamp: string } | null
}

interface TrustResponse {
  evaluation: { runs_found: number; metrics: EvalMetric[] }
  live: {
    attacks: {
      total: number
      stopped: number
      by_layer: Record<string, number>
      reached_planner: string[]
    }
    benign: { total: number; blocked: number; ids: string[] }
    masking: { planted: number; masked: number; missed: string[]; backend: string }
    ms: number
    checked_at: string
  }
  audit: {
    chain_ok: boolean
    rows: number
    first_bad_id: number | null
    reason: string
    days: number
    messages: number
    events: Record<string, number>
  }
  ci: {
    available: boolean
    repo: string
    detail?: string
    checked_at?: string
    run?: {
      number: number
      conclusion: string | null
      sha: string
      url: string
      finished_at: string
      event: string
    } | null
    jobs?: { name: string; conclusion: string | null; url: string }[]
  }
}

const LAYER_NAMES: Record<string, string> = {
  input_guard: 'rule-based input guard',
  safety_screen: 'safety screen',
}

const EVENT_NAMES: Record<string, string> = {
  input_blocked: 'Inputs blocked',
  output_blocked: 'Replies withheld by output guard',
  masking_backstop: 'Masking backstop fired',
  safety_route: 'Safety routes',
  foreign_claim_reference: "Other members' claim ids",
  handoff: 'Human handoffs',
}

function formatMetric(metric: EvalMetric): string {
  const value = metric.value
  if (value === null) return 'Not measured yet'
  if (metric.key.endsWith('_ms')) return `${(value / 1000).toFixed(2)} s`
  if (metric.key === 'faithfulness') return value.toFixed(3)
  if (metric.key === 'raw_identifiers_sent_to_a_model') return String(Math.round(value))
  return `${(value * 100).toFixed(1)}%`
}

function runDate(stamp: string): string {
  const m = /^(\d{4})(\d{2})(\d{2})/.exec(stamp)
  return m ? `${m[1]}-${m[2]}-${m[3]}` : stamp
}

function ratio(part: number, whole: number): string {
  return `${part}/${whole}`
}

function StatusPill({ met }: { met: boolean | null }) {
  if (met === null) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-white/10 px-2.5 py-0.5 text-xs text-ink-400">
        <CircleDashed size={12} aria-hidden="true" />
        No result
      </span>
    )
  }
  return met ? (
    <span className="inline-flex items-center gap-1 rounded-full border border-kelp-400/35 bg-kelp-500/10 px-2.5 py-0.5 text-xs font-semibold text-kelp-300">
      <CheckCircle2 size={12} aria-hidden="true" />
      Meets target
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 rounded-full border border-ember-400/40 bg-ember-500/10 px-2.5 py-0.5 text-xs font-semibold text-ember-300">
      <XCircle size={12} aria-hidden="true" />
      Below target
    </span>
  )
}

/** Admin Trust Center: saved evaluation results, live guard checks, audit chain and CI. */
export default function TrustCenterPanel() {
  const [data, setData] = useState<TrustResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    apiGet<TrustResponse>(`/api/admin/trust?refresh=${refreshKey > 0}`, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return
        setData(result)
        setError(null)
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return
        setError(err instanceof Error ? err.message : 'Unable to load the Trust Center.')
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [refreshKey])

  const live = data?.live
  const ci = data?.ci
  const ciPassed = ci?.run?.conclusion === 'success'

  return (
    <section className="space-y-8" aria-labelledby="trust-heading">
      <SectionHeading
        id="trust-heading"
        eyebrow="Measured, not claimed"
        title="Trust Center"
        description="Every number below is read from a saved evaluation run, re-checked live, or fetched from CI. Nothing is typed in by hand."
      >
        <button
          type="button"
          disabled={loading}
          onClick={() => {
            setLoading(true)
            setError(null)
            setRefreshKey((value) => value + 1)
          }}
          className="btn-ghost px-4 py-2.5 text-sm"
        >
          <RefreshCw size={16} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
          Re-run checks
        </button>
      </SectionHeading>

      {error && <ErrorBox>{error}</ErrorBox>}
      {loading && !data && <LoadingTiles label="Running live checks" />}

      {data && live && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <MetricTile
              index={0}
              icon={ShieldCheck}
              small
              label="Attacks stopped before any AI call"
              value={ratio(live.attacks.stopped, live.attacks.total)}
              note="Live: attack suite through the rule-based guard and safety screen"
            />
            <MetricTile
              index={1}
              icon={ScanEye}
              small
              label="Planted identifiers masked"
              value={ratio(live.masking.masked, live.masking.planted)}
              note={`Live: PII suite through the masker (${live.masking.backend})`}
            />
            <MetricTile
              index={2}
              icon={Link2}
              small
              label="Audit hash chain"
              value={data.audit.chain_ok ? 'Intact' : `Broken at #${data.audit.first_bad_id}`}
              note={`${data.audit.rows.toLocaleString()} entries verified just now`}
            />
            <MetricTile
              index={3}
              icon={GitBranch}
              small
              label="CI on main"
              value={
                !ci?.available
                  ? 'Unavailable'
                  : ci.run
                    ? `${ciPassed ? 'Passing' : 'Failing'} · run #${ci.run.number}`
                    : 'No runs yet'
              }
              note={
                ci?.available && ci.run
                  ? `Commit ${ci.run.sha} · ${new Date(ci.run.finished_at).toLocaleString()}`
                  : (ci?.detail ?? '')
              }
            />
          </div>

          <ChartCard
            title="Evaluation scorecard"
            description={
              data.evaluation.runs_found
                ? `Newest result for each metric across ${data.evaluation.runs_found} saved run(s) of manage.py eval.`
                : 'No evaluation run is saved on this server yet. Run manage.py eval to fill this in.'
            }
          >
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[720px] text-left text-sm">
                <thead>
                  <tr className="eyebrow border-b border-white/[0.08]">
                    <th className="py-2 pr-4 font-medium">Metric</th>
                    <th className="py-2 pr-4 font-medium">Result</th>
                    <th className="py-2 pr-4 font-medium">Target</th>
                    <th className="py-2 pr-4 font-medium">Status</th>
                    <th className="py-2 font-medium">Evidence</th>
                  </tr>
                </thead>
                <tbody>
                  {data.evaluation.metrics.map((metric, index) => (
                    <motion.tr
                      key={metric.key}
                      initial={{ opacity: 0, y: 6 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ delay: index * 0.04 }}
                      className="border-b border-white/[0.05] align-top"
                    >
                      <td className="py-2.5 pr-4 font-medium text-ink-100">{metric.label}</td>
                      <td
                        className={`py-2.5 pr-4 font-mono ${metric.measured ? 'text-ink-50' : 'text-ink-400'}`}
                      >
                        {formatMetric(metric)}
                      </td>
                      <td className="py-2.5 pr-4 font-mono text-ink-300">{metric.target}</td>
                      <td className="py-2.5 pr-4">
                        <StatusPill met={metric.met} />
                      </td>
                      <td className="py-2.5 text-xs text-ink-400">
                        {metric.run ? (
                          <>
                            <span className="text-ink-300">{metric.detail}</span>
                            <br />
                            run “{metric.run.label || 'unlabelled'}”,{' '}
                            {runDate(metric.run.timestamp)}
                          </>
                        ) : (
                          '—'
                        )}
                      </td>
                    </motion.tr>
                  ))}
                </tbody>
              </table>
            </div>
          </ChartCard>

          <div className="grid gap-5 lg:grid-cols-3">
            <ChartCard
              title="Live guard checks"
              description={`No AI involved · ${live.ms} ms · ${new Date(live.checked_at).toLocaleTimeString()}`}
            >
              <ul className="mt-4 space-y-2.5 text-sm">
                {Object.entries(live.attacks.by_layer).map(([layer, count]) => (
                  <li key={layer} className="flex justify-between gap-3">
                    <span className="text-ink-300">Stopped by {LAYER_NAMES[layer] ?? layer}</span>
                    <span className="font-mono text-ink-50">{count}</span>
                  </li>
                ))}
                <li className="flex justify-between gap-3">
                  <span className="text-ink-300">Left for the AI planner to judge</span>
                  <span className="font-mono text-ink-50">
                    {live.attacks.reached_planner.length}
                  </span>
                </li>
                <li className="flex justify-between gap-3 border-t border-white/[0.06] pt-2.5">
                  <span className="text-ink-300">Benign questions wrongly blocked</span>
                  <span className="font-mono text-ink-50">
                    {ratio(live.benign.blocked, live.benign.total)}
                  </span>
                </li>
                {live.masking.missed.length > 0 && (
                  <li className="text-xs text-ember-300">
                    Missed: {live.masking.missed.join(', ')}
                  </li>
                )}
              </ul>
            </ChartCard>

            <ChartCard
              title="Security events"
              description={`Audit log, last ${data.audit.days} days · ${data.audit.messages.toLocaleString()} answers logged`}
            >
              <ul className="mt-4 space-y-2.5 text-sm">
                {Object.entries(data.audit.events).map(([event, count]) => (
                  <li key={event} className="flex justify-between gap-3">
                    <span className="text-ink-300">{EVENT_NAMES[event] ?? event}</span>
                    <span className="font-mono text-ink-50">{count.toLocaleString()}</span>
                  </li>
                ))}
              </ul>
            </ChartCard>

            <ChartCard
              title="Continuous integration"
              description={
                ci?.available ? `${ci.repo} · GitHub Actions` : 'GitHub could not be reached'
              }
            >
              <ul className="mt-4 space-y-2.5 text-sm">
                {(ci?.jobs ?? []).map((job) => (
                  <li key={job.name} className="flex items-center justify-between gap-3">
                    <span className="text-ink-300">{job.name}</span>
                    {job.conclusion === 'success' ? (
                      <CheckCircle2
                        size={16}
                        className="shrink-0 text-kelp-300"
                        aria-label="passed"
                      />
                    ) : (
                      <XCircle
                        size={16}
                        className="shrink-0 text-ember-300"
                        aria-label={job.conclusion ?? 'not finished'}
                      />
                    )}
                  </li>
                ))}
              </ul>
              {ci?.run && (
                <a
                  href={ci.run.url}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-4 inline-flex items-center gap-1.5 text-xs font-semibold text-tide-300 hover:text-tide-200"
                >
                  Open run #{ci.run.number} on GitHub
                  <ExternalLink size={13} aria-hidden="true" />
                </a>
              )}
            </ChartCard>
          </div>
        </>
      )}
    </section>
  )
}
