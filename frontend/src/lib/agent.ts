import { apiGet } from './api'
import { apiPost } from './auth'
import type {
  AgentReplyItem,
  CopilotResponse,
  DraftReply,
  DraftResponse,
  Handoff,
  HandoffsResponse,
  ResolveHandoffResponse,
} from '../types/agent'

export async function getHandoffs(signal?: AbortSignal): Promise<Handoff[]> {
  const response = await apiGet<HandoffsResponse>('/api/agent/handoffs', signal)

  return response.handoffs
}

export async function resolveHandoff(handoffId: number): Promise<Handoff> {
  const response = await apiPost<ResolveHandoffResponse>(`/api/agent/handoffs/${handoffId}/resolve`)

  return response.handoff
}

export async function getCopilot(
  handoffId: number,
  signal?: AbortSignal,
): Promise<CopilotResponse> {
  return apiGet<CopilotResponse>(`/api/agent/handoffs/${handoffId}/copilot`, signal)
}

export async function writeDraft(handoffId: number): Promise<DraftReply> {
  const response = await apiPost<DraftResponse>(`/api/agent/handoffs/${handoffId}/copilot/draft`)

  return response.draft
}

export async function sendAgentReply(handoffId: number, text: string): Promise<Handoff> {
  const response = await apiPost<ResolveHandoffResponse>(`/api/agent/handoffs/${handoffId}/reply`, {
    text,
  })

  return response.handoff
}

export async function getAgentReplies(
  conversationId: number,
  signal?: AbortSignal,
): Promise<AgentReplyItem[]> {
  const response = await apiGet<{ replies: AgentReplyItem[] }>(
    `/api/handoff/${conversationId}/replies`,
    signal,
  )

  return response.replies
}
