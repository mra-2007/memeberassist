import { useState } from 'react'
import type { ReactNode } from 'react'
import { motion } from 'motion/react'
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
import type { LucideIcon } from 'lucide-react'
import type { DoneEvent } from '../types/chat'

interface SecurityPanelProps {
  response: DoneEvent | null
}

function asRecord(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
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

function DataRow({ label, value }: { label: string; value: unknown }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-white/[0.04] py-2 text-xs last:border-b-0">
      <span className="text-ink-400">{label}</span>
      <span className="min-w-0 break-all text-right font-mono text-[0.7rem] text-ink-100">
        {display(value)}
      </span>
    </div>
  )
}

function GuardStatus({ value }: { value: unknown }) {
  if (typeof value !== 'boolean') {
    return <span className="text-xs text-ink-400">Not reported</span>
  }

  return (
    <span
      className={`chip mb-1 ${
        value
          ? 'border-kelp-400/40 bg-kelp-500/10 text-kelp-300'
          : 'border-ember-400/40 bg-ember-500/10 text-ember-300'
      }`}
    >
      {value ? <ShieldCheck size={14} /> : <ShieldAlert size={14} />}
      {value ? 'Passed' : 'Blocked'}
    </span>
  )
}

function Section({
  icon: Icon,
  title,
  index,
  children,
}: {
  icon: LucideIcon
  title: string
  index: number
  children: ReactNode
}) {
  return (
    <motion.section
      initial={{ opacity: 0, x: 16 }}
      animate={{ opacity: 1, x: 0 }}
      transition={{ delay: 0.08 * index, duration: 0.45, ease: [0.16, 1, 0.3, 1] }}
      className="relative rounded-2xl border border-white/[0.07] bg-white/[0.025] p-3.5 pl-4"
    >
      <span
        aria-hidden="true"
        className="absolute -left-[21px] top-4 flex size-[11px] items-center justify-center rounded-full border border-tide-300/60 bg-abyss-900"
      >
        <span className="size-[5px] rounded-full bg-tide-300" />
      </span>
      <h3 className="mb-2.5 flex items-center gap-2 text-[0.8rem] font-semibold text-ink-50">
        <Icon size={15} className="text-tide-300" aria-hidden="true" />
        {title}
      </h3>
      {children}
    </motion.section>
  )
}

function Code({ children }: { children: ReactNode }) {
  return (
    <pre className="mt-2 whitespace-pre-wrap break-all rounded-lg border border-white/[0.05] bg-abyss-950/70 p-2.5 font-mono text-[0.68rem] text-ink-200">
      {children}
    </pre>
  )
}

export default function SecurityPanel({ response }: SecurityPanelProps) {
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

  const timingRows = Object.entries(timings).filter(
    (entry): entry is [string, number] => typeof entry[1] === 'number',
  )
  const slowest = Math.max(1, ...timingRows.map(([, time]) => time))

  return (
    <aside className="min-h-full w-full min-w-0 border-t border-white/[0.06] bg-abyss-900/70 backdrop-blur-xl lg:border-l lg:border-t-0">
      <div className="sticky top-0 z-10 border-b border-white/[0.06] bg-abyss-900/90 p-4 backdrop-blur-xl">
        <div className="flex items-center gap-2.5">
          <span className="relative flex size-8 items-center justify-center rounded-lg bg-tide-400/10 text-tide-300">
            {hasTrace && (
              <span className="absolute inset-0 animate-pulse-ring rounded-lg border border-tide-300/50" />
            )}
            <ShieldCheck size={17} aria-hidden="true" />
          </span>
          <div>
            <h2 className="display text-[0.95rem] font-bold text-ink-50">
              Security & Transparency
            </h2>
            <p className="eyebrow !text-[0.58rem]">
              {hasTrace ? 'Pipeline trace · latest answer' : 'Awaiting a trace'}
            </p>
          </div>
        </div>

        <p className="mt-3 text-xs leading-relaxed text-ink-400">
          Inspect the security pipeline behind your latest AI response.
        </p>
      </div>

      {!hasTrace ? (
        <div className="p-8 text-center">
          <div className="relative mx-auto flex size-16 items-center justify-center">
            <span className="absolute inset-0 animate-spin-slow rounded-full border border-dashed border-tide-300/30" />
            <Fingerprint size={30} className="text-ink-500" aria-hidden="true" />
          </div>

          <p className="mt-4 text-sm font-medium text-ink-100">No security trace available</p>

          <p className="mt-2 text-xs text-ink-400">
            Trace information appears when the backend returns security processing details.
          </p>
        </div>
      ) : (
        <div className="relative space-y-3 p-4 pl-8">
          <motion.span
            aria-hidden="true"
            initial={{ scaleY: 0 }}
            animate={{ scaleY: 1 }}
            transition={{ duration: 1.1, ease: [0.16, 1, 0.3, 1] }}
            className="absolute bottom-6 left-[1.05rem] top-6 w-px origin-top bg-gradient-to-b from-tide-300/70 via-tide-300/25 to-kelp-400/60"
          />

          <Section icon={ShieldCheck} title="Input validation" index={0}>
            <GuardStatus value={inputGuard.allowed} />

            <DataRow label="Category" value={inputGuard.category} />
            <DataRow label="Rules" value={inputGuard.rules} />
          </Section>

          <Section icon={LockKeyhole} title="Privacy protection" index={1}>
            <p className="mb-1.5 text-[0.7rem] font-medium text-ink-400">Masked input</p>

            <div className="whitespace-pre-wrap break-words rounded-lg border border-tide-300/20 bg-tide-400/[0.07] p-2.5 font-mono text-[0.7rem] leading-relaxed text-tide-100">
              {display(trace.masked)}
            </div>

            <button
              type="button"
              aria-expanded={showOriginal}
              onClick={() => setShowOriginal(!showOriginal)}
              className="mt-2.5 text-xs font-semibold text-tide-300 underline decoration-tide-300/40 underline-offset-4 transition hover:text-tide-200"
            >
              {showOriginal ? 'Hide original input' : 'Compare original input'}
            </button>

            {showOriginal && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                className="mt-2 overflow-hidden whitespace-pre-wrap break-words rounded-lg border border-white/[0.06] bg-abyss-950/70 p-2.5 font-mono text-[0.7rem] text-ink-200"
              >
                {display(trace.original)}
              </motion.div>
            )}

            <div className="mt-2">
              <DataRow label="NER backend" value={trace.ner_backend} />
              <DataRow label="Vault size" value={trace.vault_size} />

              {Object.entries(entities).map(([name, count]) => (
                <DataRow key={name} label={name} value={count} />
              ))}
            </div>
          </Section>

          <Section icon={Activity} title="Security signals" index={2}>
            <DataRow label="Injection score" value={signals.injection_score} />
            <DataRow label="Emotion" value={signals.emotion} />
            <DataRow label="Frustration" value={signals.frustration} />
          </Section>

          <Section icon={BrainCircuit} title="AI execution" index={3}>
            <DataRow label="Intent" value={trace.intent} />
            <DataRow label="Response path" value={trace.path} />
            <DataRow label="Retrieval confidence" value={trace.retrieval_confidence} />

            <details className="group mt-2 text-xs">
              <summary className="cursor-pointer font-semibold text-tide-300 marker:text-tide-300/50">
                Execution plan
              </summary>
              <Code>{display(trace.plan)}</Code>
            </details>

            <p className="eyebrow mt-3 !text-[0.6rem]">Tools ({tools.length})</p>

            {tools.map((item: unknown, index: number) => {
              const tool = asRecord(item)

              return (
                <div
                  key={index}
                  className="mt-2 rounded-xl border border-white/[0.05] bg-abyss-950/50 px-2.5 py-1"
                >
                  <DataRow label="Tool" value={tool.name} />
                  <DataRow label="Successful" value={tool.ok} />
                  <DataRow label="Time (ms)" value={tool.ms} />
                </div>
              )
            })}

            <p className="eyebrow mt-3 !text-[0.6rem]">AI models ({models.length})</p>

            {models.map((item: unknown, index: number) => {
              const model = asRecord(item)

              return (
                <div
                  key={index}
                  className="mt-2 rounded-xl border border-white/[0.05] bg-abyss-950/50 px-2.5 py-1"
                >
                  <DataRow label="Step" value={model.step} />
                  <DataRow label="Provider" value={model.provider} />
                  <DataRow label="Model" value={model.model} />

                  <details className="my-1.5 text-xs">
                    <summary className="cursor-pointer text-tide-300">Model details</summary>
                    <Code>{display(model)}</Code>
                  </details>
                </div>
              )
            })}
          </Section>

          <Section icon={ShieldCheck} title="Output validation" index={4}>
            <GuardStatus value={outputGuard.allowed} />

            <DataRow label="Failures" value={outputGuard.failures} />
            <DataRow label="Citations" value={outputGuard.cited} />

            {trace.output_guard_first_attempt !== undefined && (
              <DataRow label="First attempt failures" value={trace.output_guard_first_attempt} />
            )}
          </Section>

          <Section icon={FileText} title="Retrieved sources" index={5}>
            <details className="text-xs">
              <summary className="cursor-pointer text-tide-300">View retrieval details</summary>
              <Code>{display(trace.sources)}</Code>
            </details>
          </Section>

          <Section icon={Clock} title="Performance" index={6}>
            <DataRow label="Total time (ms)" value={trace.total_ms} />

            <div className="mt-2 space-y-2">
              {timingRows.map(([name, time], index) => (
                <div key={name} className="text-[0.7rem]">
                  <div className="flex justify-between gap-2">
                    <span className="text-ink-400">{`${name.replaceAll('_', ' ')} (ms)`}</span>
                    <span className="font-mono text-ink-100">{time}</span>
                  </div>
                  <div className="mt-1 h-1 overflow-hidden rounded-full bg-white/[0.05]">
                    <motion.div
                      className="h-full rounded-full bg-gradient-to-r from-tide-500 to-tide-300"
                      initial={{ width: 0 }}
                      animate={{ width: `${Math.max(2, (time / slowest) * 100)}%` }}
                      transition={{
                        delay: 0.5 + index * 0.05,
                        duration: 0.8,
                        ease: [0.16, 1, 0.3, 1],
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>

            {Object.entries(timings)
              .filter(([, time]) => typeof time !== 'number')
              .map(([name, time]) => (
                <DataRow key={name} label={`${name.replaceAll('_', ' ')} (ms)`} value={time} />
              ))}
          </Section>
        </div>
      )}
    </aside>
  )
}
