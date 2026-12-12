import { motion } from 'motion/react'
import { MapPin, Phone, Stethoscope } from 'lucide-react'
import { trackSpotlight } from './ui/spotlight'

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
    <section className="mt-4 space-y-3">
      <h3 className="eyebrow !text-[0.62rem]">Matching providers</h3>

      <p className="rounded-xl border border-signal-400/25 bg-signal-400/[0.08] p-3 text-xs leading-relaxed text-signal-200">
        Provider details are sourced from the CMS NPI Registry. Network membership is simulated.
        Confirm actual coverage with your insurer.
      </p>

      {providers.length === 0 && (
        <p className="text-sm text-ink-400">No matching providers found.</p>
      )}

      <div className="grid gap-2.5 sm:grid-cols-2">
        {providers.slice(0, 5).map((provider, index) => (
          <motion.article
            key={`${provider.name}-${index}`}
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.1 + index * 0.07, duration: 0.45 }}
            whileHover={{ y: -3 }}
            onPointerMove={trackSpotlight}
            className="panel spotlight p-4"
          >
            <div className="flex items-start gap-3">
              <span className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-tide-400/10 text-tide-300">
                <Stethoscope size={17} aria-hidden="true" />
              </span>
              <div className="min-w-0">
                <h4 className="font-semibold text-ink-50">{provider.name}</h4>
                <p className="mt-0.5 text-sm text-ink-300">{provider.specialty}</p>
              </div>
            </div>

            <p className="mt-3 flex items-center gap-1.5 text-xs text-ink-300">
              <MapPin size={13} aria-hidden="true" className="text-ink-400" />
              Location: {provider.city}
            </p>

            <p className="mt-1 flex items-center gap-1.5 font-mono text-xs text-ink-300">
              <Phone size={13} aria-hidden="true" className="text-ink-400" />
              Phone: {provider.phone || 'Not available'}
            </p>

            <span
              className={`chip mt-3 ${
                provider.in_network
                  ? 'border-kelp-400/35 bg-kelp-500/10 text-kelp-300'
                  : 'border-white/10 bg-white/[0.04] text-ink-300'
              }`}
            >
              <span
                aria-hidden="true"
                className={`size-1.5 rounded-full ${provider.in_network ? 'bg-kelp-400' : 'bg-ink-500'}`}
              />
              {provider.in_network ? 'In-network (simulated)' : 'Out-of-network (simulated)'}
            </span>
          </motion.article>
        ))}
      </div>
    </section>
  )
}
