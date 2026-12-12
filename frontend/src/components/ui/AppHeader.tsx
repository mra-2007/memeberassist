import type { ReactNode } from 'react'
import { motion } from 'motion/react'
import { LogOut } from 'lucide-react'
import { LogoMark, Wordmark } from './Logo'
import { SyntheticDataBadge } from '../SyntheticDataBadge'

interface AppHeaderProps {
  subtitle: string
  displayName: string
  role: string
  onSignOut: () => void
  /** Extra controls shown before the badge (e.g. the Security toggle). */
  actions?: ReactNode
}

function initials(name: string): string {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? '')
      .join('') || '?'
  )
}

/** The glass top bar shared by the member, agent and admin workspaces. */
export default function AppHeader({
  subtitle,
  displayName,
  role,
  onSignOut,
  actions,
}: AppHeaderProps) {
  return (
    <motion.header
      initial={{ y: -16, opacity: 0 }}
      animate={{ y: 0, opacity: 1 }}
      transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
      className="relative z-20 flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] bg-abyss-900/60 px-4 py-3 backdrop-blur-xl lg:px-6"
    >
      <div className="flex items-center gap-3">
        <LogoMark size={38} />
        <Wordmark subtitle={subtitle} />
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        {actions}
        <SyntheticDataBadge />

        <div className="hidden items-center gap-2.5 rounded-full border border-white/[0.08] bg-white/[0.03] py-1 pl-1 pr-3 sm:flex">
          <span className="flex size-7 items-center justify-center rounded-full bg-gradient-to-br from-tide-300 to-kelp-500 text-[0.7rem] font-extrabold text-abyss-950">
            {initials(displayName)}
          </span>
          <span className="leading-tight">
            <span className="block text-xs font-semibold text-ink-100">{displayName}</span>
            <span className="block text-[0.65rem] capitalize text-ink-400">{role}</span>
          </span>
        </div>

        <button type="button" onClick={onSignOut} className="btn-ghost px-3 py-2 text-xs">
          <LogOut size={15} aria-hidden="true" />
          Sign out
        </button>
      </div>
    </motion.header>
  )
}
