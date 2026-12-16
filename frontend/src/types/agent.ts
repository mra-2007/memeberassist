export interface HandoffMember {
  display_name: string
  member_id: string | null
}

export interface TranscriptMessage {
  role: string
  text: string
  path: string | null
  at: string
  frustration?: number | null
}

export type Mood = 'calm' | 'tense' | 'frustrated'

export interface HandoffSentiment {
  rolling_frustration: number
  mood: Mood
  escalation_threshold: number
  trend: number[]
}

export interface Handoff {
  id: number
  status: string
  trigger: string
  created_at: string
  resolved_at: string | null
  summary: string
  unmasked: boolean
  member: HandoffMember
  max_frustration: number
  sentiment?: HandoffSentiment
  transcript: TranscriptMessage[]
}

export interface HandoffsResponse {
  handoffs: Handoff[]
}

export interface ResolveHandoffResponse {
  handoff: Handoff
}

export interface CopilotClaim {
  claim_id: string
  service_date: string
  service: string
  billed: string
  member_owes: string
  status: string
  denial_reason: string | null
  mentioned: boolean
}

export interface CopilotPriorAuth {
  pa_id: string
  service: string
  status: string
  submitted_at: string
  missing_items: string[]
  mentioned: boolean
}

export interface CaseBrief {
  member: {
    display_name: string
    member_id: string | null
    role: string | null
    plan: string | null
    plan_type: string | null
    synthetic: boolean
  }
  issue: string
  trigger: string
  tried: string[]
  tools_used: string[]
  tool_failures: string[]
  thumbs_down: number
  claims: CopilotClaim[]
  prior_auths: CopilotPriorAuth[]
}

export interface DraftSource {
  label: string
  kind: 'record' | 'document'
  title: string
  text: string
  url: string | null
  page: number | null
  cited: boolean
}

export interface DraftReply {
  text: string
  source: 'model' | 'template'
  model: string | null
  note: string
  cited: string[]
  sources: DraftSource[]
}

export interface CopilotResponse {
  brief: CaseBrief
  draft: DraftReply | null
}

export interface DraftResponse {
  draft: DraftReply
}

export interface AgentReplyItem {
  id: number
  text: string
  at: string
}
