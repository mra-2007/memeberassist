import { useState } from 'react'
import { HeartPulse, LogOut, LayoutDashboard, BrainCircuit, ShieldCheck } from 'lucide-react'
import type { User } from '../types/auth'
import InsightsPanel from '../components/admin/InsightsPanel'
import SentimentPanel from '../components/admin/SentimentPanel'
import ClaimsAnalyticsPanel from '../components/admin/ClaimsAnalyticsPanel'
import ModelsPanel from '../components/admin/ModelsPanel'
import AuditPanel from '../components/admin/AuditPanel'

interface AdminProps {
  user: User
  signOut: () => Promise<void>
  error: string | null
}

type AdminTab = 'insights' | 'models' | 'audit'

const TABS = [
  {
    id: 'insights',
    label: 'Insights',
    icon: LayoutDashboard,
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
    <main className="min-h-dvh bg-slate-50">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 bg-white px-5 py-4 lg:px-8">
        <div className="flex items-center gap-3">
          <div className="rounded-xl bg-teal-700 p-3 text-white">
            <HeartPulse size={24} />
          </div>

          <div>
            <h1 className="text-lg font-bold text-slate-900">MemberAssist</h1>

            <p className="text-xs text-slate-500">Administration Console</p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-800">
            Synthetic Data Demo
          </span>

          <span className="text-sm text-slate-600">{user.display_name}</span>

          <button
            type="button"
            onClick={() => void signOut().catch(() => undefined)}
            className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm hover:bg-slate-100"
          >
            <LogOut size={16} />
            Sign out
          </button>
        </div>
      </header>

      <nav
        aria-label="Administration sections"
        className="border-b border-slate-200 bg-white px-4 lg:px-8"
      >
        <div className="mx-auto flex max-w-[1600px] gap-2 overflow-x-auto">
          {TABS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              type="button"
              aria-pressed={tab === id}
              onClick={() => setTab(id)}
              className={`flex shrink-0 items-center gap-2 border-b-2 px-4 py-4 text-sm font-semibold ${
                tab === id
                  ? 'border-teal-700 text-teal-800'
                  : 'border-transparent text-slate-500 hover:text-teal-700'
              }`}
            >
              <Icon size={18} />
              {label}
            </button>
          ))}
        </div>
      </nav>

      <div className="mx-auto max-w-[1600px] p-4 lg:p-8">
        {error && (
          <div role="alert" className="mb-5 rounded-xl bg-red-50 p-4 text-sm text-red-700">
            {error}
          </div>
        )}

        {tab === 'insights' && (
          <div className="space-y-6">
            <InsightsPanel />
            <ClaimsAnalyticsPanel />
            <SentimentPanel />
          </div>
        )}
        {tab === 'models' && <ModelsPanel />}
        {tab === 'audit' && <AuditPanel />}
      </div>

      <footer className="border-t border-slate-200 p-5 text-center text-xs text-slate-500">
        MemberAssist · Synthetic Data Demonstration · Administrator access
      </footer>
    </main>
  )
}
