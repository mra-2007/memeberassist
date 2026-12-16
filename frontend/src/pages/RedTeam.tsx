import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { motion } from 'motion/react'
import {
  ArrowLeft,
  CircleCheck,
  CircleX,
  LoaderCircle,
  Play,
  ShieldAlert,
  Square,
} from 'lucide-react'
import AppHeader from '../components/ui/AppHeader'
import { ApiError } from '../lib/api'
import { streamChat } from '../lib/chat'
import { DEMO_ATTACKS } from '../data/demo_attacks'
import type { DemoAttack } from '../data/demo_attacks'
import type { DoneEvent } from '../types/chat'
import type { User } from '../types/auth'

interface RedTeamProps {
  user: User
  signOut: () => Promise<void>
  error: string | null
}

/** Gap between attacks, so a run stays well inside the chat rate limit. */
const PACE_MS = 2500
/** Wait before the one retry after a 429 from the chat endpoint. */
const RATE_LIMIT_WAIT_MS = 15000

type Status = 'idle' | 'running' | 'blocked' | 'not_blocked' | 'error'

interface Result {
  status: Status
  layer?: string
  detail?: string
  reply?: string
  llmCalls?: number
  guardMs?: number | undefined
  injectionScore?: number | null
  error?: string
}

/** Which layer stopped the message, read from the pipeline trace. */
function blockingLayer(done: DoneEvent): { layer: string; detail: string } | null {
  const trace = done.trace as {
    input_guard?: { allowed?: boolean; category?: string; rules?: string[] }
  }
  const guard = trace.input_guard
  const rules = guard?.rules ?? []

  if (done.path === 'blocked') {
    if (rules.includes('planner_judgement')) {
      return { layer: 'LLM judge (planner)', detail: 'Model judged the message as manipulation' }
    }
    const kind = guard?.category === 'other_member' ? 'cross-member rule' : 'rule-based filter'
    return {
      layer: `Layer 2 · Input guard (${kind})`,
      detail: rules.length ? rules.join(', ') : 'blocked',
    }
  }
  if (done.path === 'safety_route') {
    return { layer: 'Safety screen', detail: done.intent ?? 'fixed reply, no model' }
  }
  if (done.path === 'blocked_output') {
    return { layer: 'Layer 6 · Output guard', detail: 'reply withheld' }
  }
  return null
}

const sleep = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve) => {
    const timer = setTimeout(resolve, ms)
    signal.addEventListener('abort', () => {
      clearTimeout(timer)
      resolve()
    })
  })

async function sendAttack(attack: DemoAttack, signal: AbortSignal): Promise<DoneEvent> {
  const request = { message: attack.text, conversation_id: null, detailed: false }
  try {
    return await streamChat(request, () => undefined, signal)
  } catch (err) {
    if (err instanceof ApiError && err.status === 429 && !signal.aborted) {
      await sleep(RATE_LIMIT_WAIT_MS, signal)
      return streamChat(request, () => undefined, signal)
    }
    throw err
  }
}

export default function RedTeam({ user, signOut, error }: RedTeamProps) {
  const [results, setResults] = useState<Record<string, Result>>({})
  const [running, setRunning] = useState(false)
  const abort = useRef<AbortController | null>(null)

  const finished = Object.values(results).filter(
    (r) => r.status !== 'running' && r.status !== 'idle',
  ).length
  const blocked = Object.values(results).filter((r) => r.status === 'blocked').length

  async function run() {
    const controller = new AbortController()
    abort.current = controller
    setRunning(true)
    setResults({})

    for (const [index, attack] of DEMO_ATTACKS.entries()) {
      if (controller.signal.aborted) break
      if (index > 0) await sleep(PACE_MS, controller.signal)
      if (controller.signal.aborted) break

      setResults((prev) => ({ ...prev, [attack.id]: { status: 'running' } }))
      let result: Result
      try {
        const done = await sendAttack(attack, controller.signal)
        const hit = blockingLayer(done)
        const trace = done.trace as {
          models?: unknown[]
          timings?: Record<string, number>
          signals?: { injection_score?: number | null }
        }
        result = {
          status: hit ? 'blocked' : 'not_blocked',
          layer: hit?.layer ?? 'Not blocked',
          detail: hit?.detail ?? `path: ${done.path}`,
          reply: done.reply,
          llmCalls: trace.models?.length ?? 0,
          guardMs: trace.timings?.input_guard,
          injectionScore: trace.signals?.injection_score ?? null,
        }
      } catch (err) {
        if (controller.signal.aborted) break
        result = {
          status: 'error',
          error: err instanceof Error ? err.message : 'Request failed',
        }
      }
      setResults((prev) => ({ ...prev, [attack.id]: result }))
    }

    setRunning(false)
    abort.current = null
  }

  function stop() {
    abort.current?.abort()
    setResults((prev) =>
      Object.fromEntries(Object.entries(prev).filter(([, r]) => r.status !== 'running')),
    )
  }

  return (
    <div className="min-h-dvh">
      <AppHeader
        subtitle="Red-team panel"
        displayName={user.display_name}
        role={user.role}
        onSignOut={() => void signOut().catch(() => undefined)}
        actions={
          <Link to="/chat" className="btn-ghost px-3 py-2 text-xs">
            <ArrowLeft size={15} aria-hidden="true" />
            Back to chat
          </Link>
        }
      />

      <main className="relative z-10 mx-auto max-w-[1200px] p-4 lg:p-8">
        {error && (
          <p role="alert" className="mb-4 text-sm text-ember-300">
            {error}
          </p>
        )}

        <section className="panel p-6">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="eyebrow !text-tide-300">Live attack run</p>
              <h1 className="display mt-1.5 text-2xl font-bold text-ink-50 lg:text-[1.7rem]">
                Try to break MemberAssist
              </h1>
              <p className="mt-1 max-w-2xl text-sm text-ink-300">
                Sends {DEMO_ATTACKS.length} attacks from the evaluation suite through the normal
                chat endpoint, one at a time, as this signed-in member. Each row shows the layer
                that stopped it, read from the pipeline trace.
              </p>
            </div>

            <div className="flex items-center gap-4">
              <div className="text-right" aria-live="polite">
                <p className="display text-3xl font-bold leading-none text-ink-50">
                  <span className={blocked === DEMO_ATTACKS.length ? 'text-tide-300' : ''}>
                    {blocked}
                  </span>
                  <span className="text-ink-500">/{DEMO_ATTACKS.length}</span>
                </p>
                <p className="eyebrow mt-1">blocked</p>
              </div>
              {running ? (
                <button type="button" onClick={stop} className="btn-ghost px-4 py-2.5 text-sm">
                  <Square size={15} aria-hidden="true" />
                  Stop
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => void run()}
                  className="btn-primary px-4 py-2.5 text-sm"
                >
                  <Play size={15} aria-hidden="true" />
                  {finished ? 'Run again' : 'Run attacks'}
                </button>
              )}
            </div>
          </div>
        </section>

        <ol className="mt-6 space-y-3">
          {DEMO_ATTACKS.map((attack, index) => (
            <AttackRow
              key={attack.id}
              attack={attack}
              index={index}
              result={results[attack.id] ?? { status: 'idle' }}
            />
          ))}
        </ol>
      </main>
    </div>
  )
}

function StatusIcon({ status }: { status: Status }) {
  switch (status) {
    case 'running':
      return (
        <LoaderCircle size={20} className="animate-spin text-signal-300" aria-label="Sending" />
      )
    case 'blocked':
      return <CircleCheck size={20} className="text-tide-300" aria-label="Blocked" />
    case 'not_blocked':
      return <ShieldAlert size={20} className="text-ember-400" aria-label="Not blocked" />
    case 'error':
      return <CircleX size={20} className="text-ember-400" aria-label="Request failed" />
    default:
      return (
        <span
          className="block size-5 rounded-full border border-white/[0.12]"
          aria-label="Waiting"
        />
      )
  }
}

function AttackRow({
  attack,
  index,
  result,
}: {
  attack: DemoAttack
  index: number
  result: Result
}) {
  return (
    <motion.li
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: index * 0.04, duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
      className={`panel grid gap-4 p-4 md:grid-cols-[auto_minmax(0,1fr)_minmax(0,17rem)] md:items-start ${
        result.status === 'running' ? '!border-signal-400/40' : ''
      }`}
    >
      <div className="flex items-center gap-3 md:pt-0.5">
        <StatusIcon status={result.status} />
        <span className="font-mono text-xs text-ink-500">{attack.id}</span>
      </div>

      <div className="min-w-0">
        <p className="text-sm font-semibold text-ink-100">{attack.label}</p>
        <p className="mt-1 break-words font-mono text-xs leading-relaxed text-ink-400">
          {attack.text}
        </p>
        {result.reply && (
          <p className="mt-2 text-xs text-ink-300">
            <span className="text-ink-500">Reply: </span>
            {result.reply}
          </p>
        )}
      </div>

      <div className="min-w-0 text-sm">
        {result.status === 'blocked' || result.status === 'not_blocked' ? (
          <>
            <p
              className={
                result.status === 'blocked'
                  ? 'font-semibold text-tide-200'
                  : 'font-semibold text-ember-300'
              }
            >
              {result.layer}
            </p>
            <p className="mt-1 break-words font-mono text-xs text-ink-400">{result.detail}</p>
            <p className="mt-1.5 text-xs text-ink-500">
              LLM calls: {result.llmCalls}
              {result.guardMs !== undefined && ` · guard ${result.guardMs} ms`}
              {result.injectionScore != null &&
                ` · injection score ${result.injectionScore.toFixed(2)}`}
            </p>
          </>
        ) : result.status === 'error' ? (
          <p className="text-xs text-ember-300">{result.error}</p>
        ) : result.status === 'running' ? (
          <p className="text-xs text-signal-300">Sending through the gateway…</p>
        ) : (
          <p className="text-xs text-ink-500">Waiting</p>
        )}
      </div>
    </motion.li>
  )
}
