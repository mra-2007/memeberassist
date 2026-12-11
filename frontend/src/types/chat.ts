export interface ChatRequest {
  message: string
  conversation_id: number | null
  detailed: boolean
}

export interface StageEvent {
  type: 'stage'
  label: string
}

export interface DeltaEvent {
  type: 'delta'
  text: string
}

export interface ErrorEvent {
  type: 'error'
  detail: string
}

export interface FeedbackRequest {
  message_id: number
  rating: 1 | -1
  comment?: string
}

export interface FeedbackResponse {
  ok: boolean
  handoff_id: number | null
}

export interface HandoffRequest {
  conversation_id: number
}

export interface HandoffResponse {
  handoff_id: number
  message: string
}

export interface ChatSource {
  label: string
  title: string
  section: string | null
  page: number | null
  url: string | null
}

export interface DoneEvent {
  type: 'done'
  message_id: number | null
  conversation_id: number
  reply: string
  path: string
  intent: string | null
  sources: ChatSource[]
  handoff_id: number | null
  offer_human: boolean
  can_expand: boolean
  trace: Record<string, unknown>
}

export type ChatEvent = StageEvent | DeltaEvent | ErrorEvent | DoneEvent

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  text: string
  response?: DoneEvent
  rating?: 1 | -1
  failed?: boolean
}

export interface StatementUploadResponse {
  upload_id: number
  conversation_id: number
  read_by: string
  pages: number
  codes_found: string[]
  removed_instruction_lines: number
  suggested_question: string
  note: string
}
