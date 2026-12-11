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
