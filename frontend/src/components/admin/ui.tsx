import type { ReactNode } from 'react'
import { motion } from 'motion/react'
import { AlertCircle } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import CountUp from '../ui/CountUp'
import { trackSpotlight } from '../ui/spotlight'

const ease = [0.16, 1, 0.3, 1] as const

/** Section title with a mono eyebrow, used by every admin panel. */
export function SectionHeading({
  id,
  eyebrow,
  title,
  description,
  level = 2,
  children,
}: {
  id?: string
  eyebrow?: string
  title: string
  description?: string
  level?: 2 | 3
  children?: ReactNode
}) {
  const Heading = level === 2 ? 'h2' : 'h3'
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: '-40px' }}
      transition={{ duration: 0.6, ease }}
      className="flex flex-wrap items-end justify-between gap-4"
    >
      <div>
        {eyebrow && <p className="eyebrow !text-tide-300">{eyebrow}</p>}
        <Heading
          id={id}
          className={`display mt-1.5 font-bold text-ink-50 ${level === 2 ? 'text-2xl lg:text-[1.7rem]' : 'text-xl'}`}
        >
          {title}
        </Heading>
        {description && <p className="mt-1 text-sm text-ink-300">{description}</p>}
      </div>
      {children}
    </motion.div>
  )
}

/** KPI tile: label, counting value, optional icon and note, pointer spotlight. */
export function MetricTile({
  label,
  value,
  note,
  icon: Icon,
  small = false,
  index = 0,
}: {
  label: string
  value: number | string
  note?: string
  icon?: LucideIcon
  small?: boolean
  index?: number
}) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 18 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: '-30px' }}
      transition={{ delay: index * 0.07, duration: 0.6, ease }}
      whileHover={{ y: -2 }}
      onPointerMove={trackSpotlight}
      className="panel spotlight overflow-hidden p-5"
    >
      <span
        aria-hidden="true"
        className="absolute inset-x-6 top-0 h-px bg-gradient-to-r from-transparent via-tide-300/70 to-transparent"
      />
      <div className="flex items-start justify-between gap-2">
        <p className="eyebrow leading-relaxed">{label}</p>
        {Icon && (
          <span className="flex size-9 shrink-0 items-center justify-center rounded-xl border border-tide-300/20 bg-tide-400/10 text-tide-300">
            <Icon size={17} aria-hidden="true" />
          </span>
        )}
      </div>
      <p
        className={`display mt-3 font-bold text-ink-50 ${small ? 'text-[0.95rem] leading-snug' : 'text-[1.75rem] leading-none'}`}
      >
        {small ? value : <CountUp value={value} />}
      </p>
      {note && <p className="mt-2.5 text-xs leading-relaxed text-ink-400">{note}</p>}
    </motion.div>
  )
}

/** Frosted chart container with a title and caption. */
export function ChartCard({
  title,
  description,
  children,
  className = '',
}: {
  title: string
  description?: string
  children: ReactNode
  className?: string
}) {
  return (
    <motion.section
      initial={{ opacity: 0, y: 20 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: '-40px' }}
      transition={{ duration: 0.7, ease }}
      className={`panel min-w-0 p-5 ${className}`}
    >
      <h3 className="display font-semibold text-ink-50">{title}</h3>
      {description && <p className="mt-1 text-xs text-ink-400">{description}</p>}
      {children}
    </motion.section>
  )
}

export function EmptyChart({ text = 'No activity recorded yet.' }: { text?: string }) {
  return (
    <div className="mt-4 flex h-64 flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-white/[0.08] text-sm text-ink-400">
      <span className="flex items-end gap-1" aria-hidden="true">
        {[10, 18, 12, 24, 16].map((h, i) => (
          <span key={i} className="w-2 rounded-t bg-white/[0.07]" style={{ height: h }} />
        ))}
      </span>
      {text}
    </div>
  )
}

export function ErrorBox({ children }: { children: ReactNode }) {
  return (
    <div
      role="alert"
      className="flex items-center gap-2 rounded-xl border border-ember-400/30 bg-ember-500/10 p-4 text-sm text-ember-300"
    >
      <AlertCircle size={18} className="shrink-0" />
      {children}
    </div>
  )
}

/** Shimmering placeholders shaped like the content that is loading. */
export function LoadingTiles({ label, tiles = 4 }: { label: string; tiles?: number }) {
  return (
    <div role="status">
      <span className="sr-only">{label}</span>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-hidden="true">
        {Array.from({ length: tiles }, (_, i) => (
          <div key={i} className="skeleton h-[118px] !rounded-[1.25rem]" />
        ))}
      </div>
      <div className="mt-5 grid gap-5 lg:grid-cols-2" aria-hidden="true">
        <div className="skeleton h-80 !rounded-[1.25rem]" />
        <div className="skeleton h-80 !rounded-[1.25rem]" />
      </div>
      <p className="eyebrow mt-3" aria-hidden="true">
        {label}
      </p>
    </div>
  )
}
