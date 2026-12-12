import { FlaskConical } from 'lucide-react'

/**
 * Always-visible reminder that every member, claim and amount in this
 * deployment is synthetic. Required by the project's honesty rules.
 */
export function SyntheticDataBadge({ compact = false }: { compact?: boolean }) {
  return (
    <span
      className="chip border-signal-400/30 bg-signal-400/10 text-signal-300"
      title="Every member, claim and amount here is synthetic"
    >
      <FlaskConical aria-hidden="true" className="size-3.5" />
      {compact ? 'Synthetic' : 'Synthetic demo data'}
    </span>
  )
}
