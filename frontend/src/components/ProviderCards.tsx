export interface ProviderResult {
  name: string
  specialty: string
  city: string
  phone: string | null
  in_network: boolean
}

interface Props {
  providers: ProviderResult[]
}

export default function ProviderCards({ providers }: Props) {
  return (
    <section className="mt-3 space-y-3">
      <h3 className="text-sm font-semibold text-slate-700">Matching providers</h3>

      <p className="rounded-lg bg-amber-50 p-3 text-xs text-amber-800">
        Provider details are sourced from the CMS NPI Registry. Network membership is simulated.
        Confirm actual coverage with your insurer.
      </p>

      {providers.length === 0 && (
        <p className="text-sm text-slate-500">No matching providers found.</p>
      )}

      {providers.slice(0, 5).map((provider, index) => (
        <article
          key={`${provider.name}-${index}`}
          className="rounded-xl border border-slate-200 bg-white p-4"
        >
          <h4 className="font-semibold text-slate-800">{provider.name}</h4>

          <p className="mt-1 text-sm text-slate-600">{provider.specialty}</p>

          <p className="mt-2 text-xs text-slate-500">Location: {provider.city}</p>

          <p className="mt-1 text-xs text-slate-500">Phone: {provider.phone || 'Not available'}</p>

          <span
            className={`mt-3 inline-block rounded-full px-3 py-1 text-xs font-medium ${
              provider.in_network ? 'bg-teal-50 text-teal-700' : 'bg-slate-100 text-slate-600'
            }`}
          >
            {provider.in_network ? 'In-network (simulated)' : 'Out-of-network (simulated)'}
          </span>
        </article>
      ))}
    </section>
  )
}
