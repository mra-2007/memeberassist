import { apiGet } from './api'
import type {
  AuditResponse,
  InsightsResponse,
  CountMap,
  ChartData,
  ModelStatusResponse,
  SentimentOverview,
} from '../types/admin'

export async function getInsights(signal?: AbortSignal): Promise<InsightsResponse> {
  return apiGet<InsightsResponse>('/api/admin/insights', signal)
}

export async function getSentiment(signal?: AbortSignal): Promise<SentimentOverview> {
  return apiGet<SentimentOverview>('/api/admin/sentiment', signal)
}

export async function getAuditLogs(limit = 50, signal?: AbortSignal): Promise<AuditResponse> {
  const safeLimit = Math.max(1, Math.min(200, Math.trunc(limit)))

  return apiGet<AuditResponse>(`/api/admin/audit?limit=${safeLimit}`, signal)
}

export async function getModelStatus(
  probe = false,
  signal?: AbortSignal,
): Promise<ModelStatusResponse> {
  return apiGet<ModelStatusResponse>(`/api/admin/models?probe=${probe}`, signal)
}

export function toChartData(counts: CountMap): ChartData[] {
  return Object.entries(counts)
    .map(([name, value]) => ({
      name: name.replaceAll('_', ' '),
      value,
    }))
    .sort((a, b) => b.value - a.value)
}

export function formatPercentage(value: number | null): string {
  return value === null ? 'Not available' : `${(value * 100).toFixed(1)}%`
}

export function formatLatency(value: number | null): string {
  if (value === null) return 'Not available'

  return value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${value} ms`
}
