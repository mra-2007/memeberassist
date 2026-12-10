import { useState } from 'react'
import {
  ShieldCheck,
  ShieldAlert,
  LockKeyhole,
  Activity,
  BrainCircuit,
  Clock,
  Fingerprint,
  FileText,
} from 'lucide-react'
import type { DoneEvent } from '../types/chat'

interface SecurityPanelProps {
  response: DoneEvent | null
}

function asRecord(value: unknown): Record<string, unknown> {
  return value !== null &&
    typeof value === 'object' &&
    !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
}

function display(value: unknown): string {
  if (value === null || value === undefined) {
    return 'Not available'
  }

  if (typeof value === 'boolean') {
    return value ? 'Yes' : 'No'
  }

  if (typeof value === 'object') {
    return JSON.stringify(value, null, 2)
  }

  return String(value)
}

function DataRow({
  label,
  value,
}: {
  label: string
  value: unknown
}) {
  return (
    <div className="flex items-start justify-between gap-3 py-2 text-xs">
      <span className="text-slate-500">{label}</span>
      <span className="min-w-0 break-all text-right font-medium text-slate-800">
        {display(value)}
      </span>
    </div>
  )
}

function GuardStatus({ value }: { value: unknown }) {
  if (typeof value !== 'boolean') {
    return (
      <span className="text-xs text-slate-500">
        Not reported
      </span>
    )
  }

  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-xs font-semibold ${
      value
        ? 'bg-teal-100 text-teal-800'
        : 'bg-red-100 text-red-800'
    }`}>
      {value
        ? <ShieldCheck size={14} />
        : <ShieldAlert size={14} />}
      {value ? 'Passed' : 'Blocked'}
    </span>
  )
}

export default function SecurityPanel({
  response,
}: SecurityPanelProps) {
  const [showOriginal, setShowOriginal] = useState(false)

  const trace = response?.trace ?? {}
  const inputGuard = asRecord(trace.input_guard)
  const outputGuard = asRecord(trace.output_guard)
  const signals = asRecord(trace.signals)
  const entities = asRecord(trace.entities)
  const timings = asRecord(trace.timings)

  const tools = Array.isArray(trace.tools) ? trace.tools : []
  const models = Array.isArray(trace.models) ? trace.models : []

  const hasTrace = Object.keys(trace).length > 0

  return (
    <aside className="w-full shrink-0 overflow-y-auto border-t border-slate-200 bg-white xl:w-80 xl:border-l xl:border-t-0">

      <div className="border-b border-slate-200 p-4">
        <div className="flex items-center gap-2 text-teal-800">
          <ShieldCheck size={22} />
          <h2 className="font-bold">
            Security & Transparency
          </h2>
        </div>

        <p className="mt-2 text-xs leading-relaxed text-slate-500">
          Inspect the security pipeline behind your latest AI response.
        </p>
      </div>

      {!hasTrace ? (
        <div className="p-6 text-center">
          <Fingerprint
            size={36}
            className="mx-auto text-slate-300"
          />

          <p className="mt-4 text-sm font-medium text-slate-700">
            No security trace available
          </p>

          <p className="mt-2 text-xs text-slate-500">
            Trace information appears when the backend returns
            security processing details.
          </p>
        </div>
      ) : (
        <div className="space-y-4 p-4">

          <section className="rounded-xl border border-slate-200 p-3">
            <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-800">
              <ShieldCheck size={17} className="text-teal-700" />
              Input validation
            </h3>

            <GuardStatus value={inputGuard.allowed} />

            <DataRow label="Category" value={inputGuard.category} />
            <DataRow label="Rules" value={inputGuard.rules} />
          </section>

          <section className="rounded-xl border border-slate-200 p-3">
            <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-800">
              <LockKeyhole size={17} className="text-teal-700" />
              Privacy protection
            </h3>

            <p className="mb-2 text-xs font-medium text-slate-500">
              Masked input
            </p>

            <div className="whitespace-pre-wrap break-words rounded-lg bg-teal-50 p-3 text-xs text-teal-900">
              {display(trace.masked)}
            </div>

            <button
              type="button"
              aria-expanded={showOriginal}
              onClick={() => setShowOriginal(!showOriginal)}
              className="mt-3 text-xs font-semibold text-teal-700 underline"
            >
              {showOriginal ? 'Hide original input' : 'Compare original input'}
            </button>

            {showOriginal && (
              <div className="mt-2 whitespace-pre-wrap break-words rounded-lg bg-slate-100 p-3 text-xs text-slate-700">
                {display(trace.original)}
              </div>
            )}

            <DataRow label="NER backend" value={trace.ner_backend} />
            <DataRow label="Vault size" value={trace.vault_size} />

            {Object.entries(entities).map(([name, count]) => (
              <DataRow key={name} label={name} value={count} />
            ))}
          </section>

          <section className="rounded-xl border border-slate-200 p-3">
            <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-800">
              <Activity size={17} className="text-teal-700" />
              Security signals
            </h3>

            <DataRow label="Injection score" value={signals.injection_score} />
            <DataRow label="Emotion" value={signals.emotion} />
            <DataRow label="Frustration" value={signals.frustration} />
          </section>

          <section className="rounded-xl border border-slate-200 p-3">
            <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-800">
              <BrainCircuit size={17} className="text-teal-700" />
              AI execution
            </h3>

            <DataRow label="Intent" value={trace.intent} />
            <DataRow label="Response path" value={trace.path} />
            <DataRow label="Retrieval confidence" value={trace.retrieval_confidence} />

            <details className="mt-3 text-xs">
              <summary className="cursor-pointer font-semibold text-teal-700">
                Execution plan
              </summary>
              <pre className="mt-2 whitespace-pre-wrap break-all rounded-lg bg-slate-50 p-2">
                {display(trace.plan)}
              </pre>
            </details>

            <p className="mt-3 text-xs font-semibold text-slate-600">
              Tools ({tools.length})
            </p>

            {tools.map((item: unknown, index: number) => {
              const tool = asRecord(item)

              return (
                <div key={index} className="mt-2 rounded-lg bg-slate-50 p-2">
                  <DataRow label="Tool" value={tool.name} />
                  <DataRow label="Successful" value={tool.ok} />
                  <DataRow label="Time (ms)" value={tool.ms} />
                </div>
              )
            })}

            <p className="mt-3 text-xs font-semibold text-slate-600">
              AI models ({models.length})
            </p>

            {models.map((item: unknown, index: number) => {
              const model = asRecord(item)

              return (
                <div key={index} className="mt-2 rounded-lg bg-slate-50 p-2">
                  <DataRow label="Step" value={model.step} />
                  <DataRow label="Provider" value={model.provider} />
                  <DataRow label="Model" value={model.model} />

                  <details className="mt-2 text-xs">
                    <summary className="cursor-pointer text-teal-700">
                      Model details
                    </summary>
                    <pre className="mt-2 whitespace-pre-wrap break-all">
                      {display(model)}
                    </pre>
                  </details>
                </div>
              )
            })}
          </section>

          <section className="rounded-xl border border-slate-200 p-3">
            <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-800">
              <ShieldCheck size={17} className="text-teal-700" />
              Output validation
            </h3>

            <GuardStatus value={outputGuard.allowed} />

            <DataRow label="Failures" value={outputGuard.failures} />
            <DataRow label="Citations" value={outputGuard.cited} />

            {trace.output_guard_first_attempt !== undefined && (
              <DataRow
                label="First attempt failures"
                value={trace.output_guard_first_attempt}
              />
            )}
          </section>

          <section className="rounded-xl border border-slate-200 p-3">
            <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-800">
              <FileText size={17} className="text-teal-700" />
              Retrieved sources
            </h3>

            <details className="text-xs">
              <summary className="cursor-pointer text-teal-700">
                View retrieval details
              </summary>
              <pre className="mt-2 whitespace-pre-wrap break-all rounded-lg bg-slate-50 p-2">
                {display(trace.sources)}
              </pre>
            </details>
          </section>

          <section className="rounded-xl border border-slate-200 p-3">
            <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-slate-800">
              <Clock size={17} className="text-teal-700" />
              Performance
            </h3>

            <DataRow label="Total time (ms)" value={trace.total_ms} />

            {Object.entries(timings).map(([name, time]) => (
              <DataRow
                key={name}
                label={`${name.replaceAll('_', ' ')} (ms)`}
                value={time}
              />
            ))}
          </section>

        </div>
      )}

    </aside>
  )
}
