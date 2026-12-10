export interface HandoffMember {
  display_name: string
  member_id: string | null
}

export interface TranscriptMessage {
  role: string
  text: string
  path: string | null
  at: string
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
  transcript: TranscriptMessage[]
}

export interface HandoffsResponse {
  handoffs: Handoff[]
}

export interface ResolveHandoffResponse {
  handoff: Handoff
}
