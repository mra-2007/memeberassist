import { useEffect, useState } from 'react'
import {
  BrainCircuit,
  Cloud,
  Server,
  ShieldCheck,
  RefreshCw,
  LoaderCircle,
  AlertCircle,
  Activity,
} from 'lucide-react'
import { getModelStatus, formatLatency } from '../../lib/admin'
import type { ModelStatusResponse } from '../../types/admin'

function StatusBadge({
  status,
}: {
  status: string
}) {
  const positive = ['ready', 'reachable', 'configured'].includes(status)
  const negative = ['failed', 'unreachable', 'not configured'].includes(status)

  return (
    <span className={`rounded-full px-3 py-1 text-xs font-semibold capitalize ${
      positive
        ? 'bg-teal-100 text-teal-800'
        : negative
          ? 'bg-red-100 text-red-700'
          : 'bg-amber-100 text-amber-800'
    }`}>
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

        setError(
          err instanceof Error
            ? err.message
            : 'Unable to retrieve model status.',
        )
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

  return (
    <section className="space-y-6">

      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-slate-900">
            AI model monitoring
          </h2>

          <p className="mt-1 text-sm text-slate-500">
            Live status of cloud providers and local AI models.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => refresh(false)}
            className="flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-teal-800 disabled:opacity-50"
          >
            <RefreshCw
              size={17}
              className={loading ? 'animate-spin' : ''}
            />
            Refresh
          </button>

          <button
            type="button"
            disabled={loading}
            onClick={() => refresh(true)}
            className="flex items-center gap-2 rounded-xl bg-teal-700 px-4 py-2 text-sm font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
          >
            <Activity size={17} />
            Test providers
          </button>
        </div>
      </div>

      <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
        Testing providers sends real AI requests and may consume API credits.
        Normal refresh does not send test prompts.
      </div>

      {error && (
        <div role="alert" className="flex items-center gap-2 rounded-xl bg-red-50 p-4 text-sm text-red-700">
          <AlertCircle size={18} />
          {error}
        </div>
      )}

      {loading && (
        <div role="status" className="flex items-center gap-3 rounded-xl bg-white p-5 text-sm text-slate-600">
          <LoaderCircle className="animate-spin text-teal-700" />
          {request.probe
            ? 'Testing configured AI providers...'
            : 'Loading model status...'}
        </div>
      )}

      {data && (
        <>
          <div className="grid gap-4 lg:grid-cols-3">

            <div className="rounded-2xl border border-slate-200 bg-white p-5">
              <ShieldCheck className="text-teal-700" />

              <h3 className="mt-3 text-sm font-semibold text-slate-500">
                Privacy mode
              </h3>

              <p className="mt-2 text-xl font-bold capitalize text-slate-900">
                {data.privacy_mode ? 'Enabled — Local AI only' : 'Disabled — Cloud AI permitted'}
              </p>
            </div>

            {[
              { title: 'Main model order', order: data.main_order },
              { title: 'Auxiliary model order', order: data.aux_order },
            ].map((chain) => (
              <div
                key={chain.title}
                className="rounded-2xl border border-slate-200 bg-white p-5"
              >
                <BrainCircuit className="text-teal-700" />

                <h3 className="mt-3 text-sm font-semibold text-slate-500">
                  {chain.title}
                </h3>

                <ol className="mt-3 space-y-2">
                  {chain.order.map((name, index) => (
                    <li
                      key={`${name}-${index}`}
                      className="rounded-lg bg-slate-50 px-3 py-2 text-sm font-medium"
                    >
                      {index + 1}. {name}
                    </li>
                  ))}
                </ol>
              </div>
            ))}

          </div>

          <h3 className="text-xl font-bold text-slate-900">
            AI providers
          </h3>

          {data.providers.length === 0 && (
            <p className="text-sm text-slate-500">
              No providers reported.
            </p>
          )}

          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">

            {data.providers.map((provider) => (
              <article
                key={provider.name}
                className="min-w-0 rounded-2xl border border-slate-200 bg-white p-5"
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2">
                    {provider.runs === 'local'
                      ? <Server size={20} className="text-teal-700" />
                      : <Cloud size={20} className="text-teal-700" />}

                    <h4 className="font-bold capitalize text-slate-900">
                      {provider.name}
                    </h4>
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

                <dl className="mt-5 space-y-3 text-sm">
                  <div>
                    <dt className="text-xs text-slate-500">Model</dt>
                    <dd className="mt-1 break-all font-medium">
                      {provider.model ?? 'Not available'}
                    </dd>
                  </div>

                  <div>
                    <dt className="text-xs text-slate-500">Execution</dt>
                    <dd className="mt-1 capitalize">
                      {provider.runs}
                    </dd>
                  </div>

                  <div>
                    <dt className="text-xs text-slate-500">Last latency</dt>
                    <dd className="mt-1 font-medium">
                      {formatLatency(provider.last_ms)}
                    </dd>
                  </div>
                </dl>

                {provider.detail && (
                  <p className="mt-4 break-words rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
                    {provider.detail}
                  </p>
                )}
              </article>
            ))}

          </div>

          <h3 className="text-xl font-bold text-slate-900">
            Local AI models
          </h3>

          <div className="grid gap-4 md:grid-cols-2">

            {data.local_models.map((model, index) => (
              <article
                key={`${model.name}-${index}`}
                className="min-w-0 rounded-2xl border border-slate-200 bg-white p-5"
              >
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <Server size={22} className="text-teal-700" />
                  <StatusBadge status={model.state ?? 'unknown'} />
                </div>

                <h4 className="mt-3 break-all font-bold text-slate-900">
                  {model.name}
                </h4>

                <p className="mt-2 text-sm text-slate-600">
                  {model.job ?? 'Local AI processing'}
                </p>

                {model.load_ms !== undefined && (
                  <p className="mt-2 text-xs text-slate-500">
                    Load time: {formatLatency(model.load_ms)}
                  </p>
                )}

                {model.detail && (
                  <p className="mt-3 break-words rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
                    {model.detail}
                  </p>
                )}
              </article>
            ))}

          </div>
        </>
      )}

    </section>
  )
}
