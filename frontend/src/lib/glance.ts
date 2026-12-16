import { apiGet } from './api'
import type { PlanGlance } from '../types/glance'

/** The signed-in member's plan year on one page. Database reads only, no AI. */
export function fetchGlance(signal?: AbortSignal): Promise<PlanGlance> {
  return apiGet<PlanGlance>('/api/member/glance', signal)
}

/** "1500.00" -> "$1,500.00" */
export function dollars(value: string): string {
  const n = Number(value)
  return Number.isFinite(n)
    ? n.toLocaleString('en-US', { style: 'currency', currency: 'USD' })
    : value
}

/** "2026-12-15" -> "Dec 15, 2026" without time-zone drift. */
export function shortDate(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  if (!y || !m || !d) return iso
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'UTC',
  })
}
