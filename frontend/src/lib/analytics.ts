import { ApiError, apiGet } from './api'
import { apiPost } from './auth'
import type {
  AskResponse,
  ColumnKind,
  ReportParam,
  ReportResult,
  ReportValue,
  TemplatesResponse,
} from '../types/analytics'

export async function getTemplates(signal?: AbortSignal): Promise<TemplatesResponse> {
  return apiGet<TemplatesResponse>('/api/analytics/templates', signal)
}

export async function runReport(
  id: string,
  values: Record<string, string | number>,
  signal?: AbortSignal,
): Promise<ReportResult> {
  const query = new URLSearchParams(
    Object.entries(values).map(([key, value]) => [key, String(value)]),
  ).toString()
  const path = `/api/analytics/reports/${encodeURIComponent(id)}${query ? `?${query}` : ''}`
  return apiGet<ReportResult>(path, signal)
}

export async function askAnalytics(question: string): Promise<AskResponse> {
  return apiPost<AskResponse>('/api/analytics/ask', { question })
}

export function defaultValues(params: ReportParam[]): Record<string, string | number> {
  return Object.fromEntries(params.map((p) => [p.name, p.default]))
}

const PARAM_PRESETS: Record<string, number[]> = {
  months: [0, 3, 6, 12, 24],
  days: [0, 7, 30, 90, 365],
  limit: [5, 10, 15, 20],
}

/** Options for a parameter's select box, kept inside the server's allowed range. */
export function paramOptions(param: ReportParam): { value: string; label: string }[] {
  if (param.kind === 'choice') {
    return (param.choices ?? []).map((choice) => ({ value: choice, label: humanize(choice) }))
  }
  const lo = param.minimum ?? -Infinity
  const hi = param.maximum ?? Infinity
  const presets = (PARAM_PRESETS[param.name] ?? [Number(param.default)]).filter(
    (n) => n >= lo && n <= hi,
  )
  if (!presets.includes(Number(param.default))) presets.unshift(Number(param.default))
  return presets.map((n) => ({ value: String(n), label: presetLabel(param.name, n) }))
}

function presetLabel(name: string, n: number): string {
  if ((name === 'months' || name === 'days') && n === 0) return 'All time'
  if (name === 'months') return n === 12 ? 'Last 12 months' : `Last ${n} months`
  if (name === 'days') return `Last ${n} days`
  if (name === 'limit') return `Top ${n}`
  return String(n)
}

export function humanize(value: string): string {
  const text = value.replaceAll('_', ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

export function paramLabel(name: string): string {
  return (
    { months: 'Period', days: 'Period', limit: 'Show', metric: 'Rank by', group_by: 'Group by' }[
      name
    ] ?? humanize(name)
  )
}

export function formatCell(value: ReportValue, kind: ColumnKind): string {
  if (value === null || value === undefined) return '—'
  if (kind === 'text') return String(value)
  const n = Number(value)
  switch (kind) {
    case 'money':
      return n.toLocaleString('en-US', { style: 'currency', currency: 'USD' })
    case 'percent':
      return `${(n * 100).toFixed(1)}%`
    case 'days':
      return `${n.toFixed(1)} days`
    default:
      return n.toLocaleString('en-US')
  }
}

/** A message an admin can act on, instead of "GET … failed with 403". */
export function errorMessage(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Your session has expired. Sign in again.'
    if (error.status === 403) return 'Staff analytics is for administrators only.'
    if (error.status === 503) return error.message
    if (error.message && !error.message.startsWith('GET ')) return error.message
  }
  return fallback
}
