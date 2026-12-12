import { useEffect, useState } from 'react'
import {
  BrainCircuit,
  Cloud,
  Server,
  ShieldCheck,
  RefreshCw,
  Activity,
  ChevronRight,
} from 'lucide-react'
import { motion } from 'motion/react'
import { getModelStatus, formatLatency } from '../../lib/admin'
import type { ModelStatusResponse } from '../../types/admin'
import { ErrorBox, LoadingTiles, SectionHeading } from './ui'
import { trackSpotlight } from '../ui/spotlight'

function StatusBadge({ status }: { status: string }) {
  const positive = ['ready', 'reachable', 'configured'].includes(status)
  const negative = ['failed', 'unreachable', 'not configured'].includes(status)

  return (
    <span
      className={`chip capitalize ${
        positive
          ? 'border-kelp-400/35 bg-kelp-500/10 text-kelp-300'
          : negative
            ? 'border-ember-400/35 bg-ember-500/10 text-ember-300'
            : 'border-signal-400/35 bg-signal-400/10 text-signal-300'
      }`}
    >
      <span className="relative flex size-1.5" aria-hidden="true">
        {positive && <span className="absolute inset-0 animate-ping rounded-full bg-kelp-400/80" />}
        <span
          className={`relative size-1.5 rounded-full ${
            positive ? 'bg-kelp-400' : negative ? 'bg-ember-400' : 'bg-signal-400'
          }`}
        />
      </span>
      {status.replaceAll('_', ' ')}
    </span>
  )
}

export default function ModelsPanel() {
  const [data, setData] = useState<ModelStatusResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [request, setRequest] = useState({
    id: 0,
    probe: false,
  })

  useEffect(() => {
    const controller = new AbortController()

    getModelStatus(request.probe, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return
        setData(result)
        setError(null)
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return

        setError(err instanceof Error ? err.message : 'Unable to retrieve model status.')
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false)
        }
      })

    return () => controller.abort()
  }, [request])

  function refresh(probe: boolean) {
    setLoading(true)
    setError(null)
    setRequest((previous) => ({
      id: previous.id + 1,
      probe,
    }))
  }

  const card = 'panel spotlight min-w-0 p-5'
  const rise = (index: number) => ({
    initial: { opacity: 0, y: 16 },
    animate: { opacity: 1, y: 0 },
    transition: { delay: index * 0.06, duration: 0.55, ease: [0.16, 1, 0.3, 1] as const },
  })

  return (
    <section className="space-y-6">
      <SectionHeading
        eyebrow="Model fleet"
        title="AI model monitoring"
        description="Live status of cloud providers and local AI models."
      >
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => refresh(false)}
            className="btn-ghost px-4 py-2.5 text-sm"
          >
            <RefreshCw size={16} className={loading ? 'animate-spin' : ''} aria-hidden="true" />
            Refresh
          </button>

          <button
            type="button"
            disabled={loading}
            onClick={() => refresh(true)}
            className="btn-primary px-4 py-2.5 text-sm"
          >
            <Activity size={16} aria-hidden="true" />
            Test providers
          </button>
        </div>
      </SectionHeading>

      <div className="rounded-xl border border-signal-400/25 bg-signal-400/[0.07] p-4 text-sm text-signal-200">
        Testing providers sends real AI requests and may consume API credits. Normal refresh does
        not send test prompts.
      </div>

      {error && <ErrorBox>{error}</ErrorBox>}

      {loading && !data && (
        <LoadingTiles
          tiles={3}
          label={request.probe ? 'Testing configured AI providers...' : 'Loading model status...'}
        />
      )}

      {loading && data && (
        <div
          role="status"
          className="flex items-center gap-3 rounded-xl border border-tide-300/20 bg-tide-400/[0.06] p-4 text-sm text-tide-100"
        >
          <span
            className="h-[2px] w-24 overflow-hidden rounded-full bg-white/[0.08]"
            aria-hidden="true"
          >
            <span className="block h-full w-1/3 animate-scan rounded-full bg-tide-300" />
          </span>
          {request.probe ? 'Testing configured AI providers...' : 'Loading model status...'}
        </div>
      )}

      {data && (
        <>
          <div className="grid gap-4 lg:grid-cols-3">
            <motion.div {...rise(0)} onPointerMove={trackSpotlight} className={card}>
              <span
                className={`flex size-10 items-center justify-center rounded-xl ${
                  data.privacy_mode
                    ? 'bg-kelp-500/15 text-kelp-300'
                    : 'bg-tide-400/10 text-tide-300'
                }`}
              >
                <ShieldCheck size={19} aria-hidden="true" />
              </span>

              <h3 className="eyebrow mt-4">Privacy mode</h3>

              <p className="display mt-2 text-xl font-bold text-ink-50">
                {data.privacy_mode ? 'Enabled — Local AI only' : 'Disabled — Cloud AI permitted'}
              </p>
            </motion.div>

            {[
              { title: 'Main model order', order: data.main_order },
              { title: 'Auxiliary model order', order: data.aux_order },
            ].map((chain, chainIndex) => (
              <motion.div
                key={chain.title}
                {...rise(chainIndex + 1)}
                onPointerMove={trackSpotlight}
                className={card}
              >
                <span className="flex size-10 items-center justify-center rounded-xl bg-tide-400/10 text-tide-300">
                  <BrainCircuit size={19} aria-hidden="true" />
                </span>

                <h3 className="eyebrow mt-4">{chain.title}</h3>

                <ol className="mt-3 flex flex-wrap items-center gap-1.5">
                  {chain.order.map((name, index) => (
                    <li key={`${name}-${index}`} className="flex items-center gap-1.5">
                      <motion.span
                        initial={{ opacity: 0, scale: 0.8 }}
                        animate={{ opacity: 1, scale: 1 }}
                        transition={{ delay: 0.3 + index * 0.12 }}
                        className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-sm font-medium ${
                          index === 0
                            ? 'border-tide-300/45 bg-tide-400/10 text-tide-100'
                            : 'border-white/[0.07] bg-white/[0.03] text-ink-200'
                        }`}
                      >
                        <span className="font-mono text-[0.65rem] text-ink-400">{index + 1}.</span>
                        {name}
                      </motion.span>
                      {index < chain.order.length - 1 && (
                        <ChevronRight size={14} className="text-ink-500" aria-hidden="true" />
                      )}
                    </li>
                  ))}
                </ol>
              </motion.div>
            ))}
          </div>

          <SectionHeading level={3} eyebrow="Cloud and local" title="AI providers" />

          {data.providers.length === 0 && (
            <p className="text-sm text-ink-400">No providers reported.</p>
          )}

          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {data.providers.map((provider, index) => (
              <motion.article
                key={provider.name}
                {...rise(index)}
                whileHover={{ y: -3 }}
                onPointerMove={trackSpotlight}
                className={card}
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5">
                    <span className="flex size-9 items-center justify-center rounded-xl bg-white/[0.04] text-tide-300">
                      {provider.runs === 'local' ? (
                        <Server size={17} aria-hidden="true" />
                      ) : (
                        <Cloud size={17} aria-hidden="true" />
                      )}
                    </span>

                    <h4 className="display font-bold capitalize text-ink-50">{provider.name}</h4>
                  </div>

                  <StatusBadge
                    status={
                      !provider.configured
                        ? 'not configured'
                        : provider.reachable === true
                          ? 'reachable'
                          : provider.reachable === false
                            ? 'unreachable'
                            : 'not tested'
                    }
                  />
                </div>

                <dl className="mt-5 grid grid-cols-2 gap-3 text-sm">
                  <div className="col-span-2">
                    <dt className="eyebrow !text-[0.58rem]">Model</dt>
                    <dd className="mt-1 break-all font-mono text-[0.78rem] text-ink-100">
                      {provider.model ?? 'Not available'}
                    </dd>
                  </div>

                  <div>
                    <dt className="eyebrow !text-[0.58rem]">Execution</dt>
                    <dd className="mt-1 capitalize text-ink-200">{provider.runs}</dd>
                  </div>

                  <div>
                    <dt className="eyebrow !text-[0.58rem]">Last latency</dt>
                    <dd className="mt-1 font-mono text-ink-100">
                      {formatLatency(provider.last_ms)}
                    </dd>
                  </div>
                </dl>

                {provider.detail && (
                  <p className="mt-4 break-words rounded-lg border border-white/[0.05] bg-abyss-950/50 p-3 text-xs text-ink-300">
                    {provider.detail}
                  </p>
                )}
              </motion.article>
            ))}
          </div>

          <SectionHeading level={3} eyebrow="On this server" title="Local AI models" />

          <div className="grid gap-4 md:grid-cols-2">
            {data.local_models.map((model, index) => (
              <motion.article
                key={`${model.name}-${index}`}
                {...rise(index)}
                whileHover={{ y: -3 }}
                onPointerMove={trackSpotlight}
                className={card}
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <span className="flex size-9 items-center justify-center rounded-xl bg-white/[0.04] text-tide-300">
                    <Server size={17} aria-hidden="true" />
                  </span>
                  <StatusBadge status={model.state ?? 'unknown'} />
                </div>

                <h4 className="mt-3 break-all font-mono text-sm font-semibold text-ink-50">
                  {model.name}
                </h4>

                <p className="mt-1.5 text-sm text-ink-300">{model.job ?? 'Local AI processing'}</p>

                {model.load_ms !== undefined && (
                  <p className="mt-2 font-mono text-xs text-ink-400">
                    Load time: {formatLatency(model.load_ms)}
                  </p>
                )}

                {model.detail && (
                  <p className="mt-3 break-words rounded-lg border border-white/[0.05] bg-abyss-950/50 p-3 text-xs text-ink-300">
                    {model.detail}
                  </p>
                )}
              </motion.article>
            ))}
          </div>
        </>
      )}
    </section>
  )
}
