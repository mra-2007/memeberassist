import { apiGet } from './api'
import { apiPost } from './auth'
import type {
  Handoff,
  HandoffsResponse,
  ResolveHandoffResponse,
} from '../types/agent'

export async function getHandoffs(
  signal?: AbortSignal,
): Promise<Handoff[]> {
  const response = await apiGet<HandoffsResponse>(
    '/api/agent/handoffs',
    signal,
  )

  return response.handoffs
}

export async function resolveHandoff(
  handoffId: number,
): Promise<Handoff> {
  const response = await apiPost<ResolveHandoffResponse>(
    `/api/agent/handoffs/${handoffId}/resolve`,
  )

  return response.handoff
}
