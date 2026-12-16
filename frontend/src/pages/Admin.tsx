import { useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { LayoutDashboard, BrainCircuit, ShieldCheck, ChartColumn, BadgeCheck } from 'lucide-react'
import AppHeader from '../components/ui/AppHeader'
import type { User } from '../types/auth'
import InsightsPanel from '../components/admin/InsightsPanel'
import SentimentPanel from '../components/admin/SentimentPanel'
import ClaimsAnalyticsPanel from '../components/admin/ClaimsAnalyticsPanel'
import ModelsPanel from '../components/admin/ModelsPanel'
import AuditPanel from '../components/admin/AuditPanel'
import Analytics from './Analytics'
import TrustCenterPanel from '../components/admin/TrustCenterPanel'

interface AdminProps {
  user: User
  signOut: () => Promise<void>
  error: string | null
}

type AdminTab = 'insights' | 'analytics' | 'trust' | 'models' | 'audit'

const TABS = [
  {
    id: 'insights',
    label: 'Insights',
    icon: LayoutDashboard,
  },
  {
    id: 'analytics',
    label: 'Staff analytics',
    icon: ChartColumn,
  },
  {
    id: 'trust',
    label: 'Trust Center',
    icon: BadgeCheck,
  },
  {
    id: 'models',
    label: 'AI Models',
    icon: BrainCircuit,
  },
  {
    id: 'audit',
    label: 'Audit Logs',
    icon: ShieldCheck,
  },
] as const

export default function Admin({ user, signOut, error }: AdminProps) {
  const [tab, setTab] = useState<AdminTab>('insights')

  return (
    <main className="min-h-dvh">
      <AppHeader
        subtitle="Administration console"
        displayName={user.display_name}
        role={user.role}
        onSignOut={() => void signOut().catch(() => undefined)}
      />

      <nav
        aria-label="Administration sections"
        className="sticky top-0 z-20 border-b border-white/[0.06] bg-abyss-900/70 px-4 backdrop-blur-xl lg:px-8"
      >
        <div className="mx-auto flex max-w-[1600px] gap-1 overflow-x-auto py-2">
          {TABS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              aria-pressed={tab === id}
              onClick={() => setTab(id)}
              className={`relative flex shrink-0 items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-semibold transition-colors ${
                tab === id ? 'text-tide-100' : 'text-ink-400 hover:text-ink-100'
              }`}
            >
              {tab === id && (
                <motion.span
                  layoutId="admin-tab"
                  className="absolute inset-0 rounded-xl border border-tide-300/35 bg-tide-400/10"
                  transition={{ type: 'spring', stiffness: 380, damping: 32 }}
                />
              )}
              <Icon size={17} className="relative" aria-hidden="true" />
              <span className="relative">{label}</span>
            </button>
          ))}
        </div>
      </nav>

      <div className="relative z-10 mx-auto max-w-[1600px] p-4 lg:p-8">
        {error && (
          <div
            role="alert"
            className="mb-5 rounded-xl border border-ember-400/30 bg-ember-500/10 p-4 text-sm text-ember-300"
          >
            {error}
          </div>
        )}

        <AnimatePresence mode="wait">
          <motion.div
            key={tab}
            initial={{ opacity: 0, y: 16 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -10 }}
            transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
          >
            {tab === 'insights' && (
              <div className="space-y-12">
                <InsightsPanel />
                <ClaimsAnalyticsPanel />
                <SentimentPanel />
              </div>
            )}
            {tab === 'analytics' && <Analytics />}
            {tab === 'trust' && <TrustCenterPanel />}
            {tab === 'models' && <ModelsPanel />}
            {tab === 'audit' && <AuditPanel />}
          </motion.div>
        </AnimatePresence>
      </div>

      <footer className="relative z-10 border-t border-white/[0.06] p-5 text-center">
        <p className="eyebrow">
          MemberAssist · Synthetic Data Demonstration · Administrator access
        </p>
      </footer>
    </main>
  )
}
