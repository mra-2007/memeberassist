export type CountMap = Record<string, number>

export interface AuditChain {
  ok: boolean
  rows: number
  first_bad_id: number | null
  reason: string | null
}

export interface AuditEvent {
  id: number
  ts: string
  user_id: number | null
  conversation_id: number | null
  event: string
  details: unknown
  hash: string
}

export interface AuditResponse {
  chain: AuditChain
  events: AuditEvent[]
}

export interface FeedbackStats {
  up: number
  down: number
}

export interface ChatInsights {
  conversations: number
  handed_off: number
  containment_rate: number | null
  answers_by_path: CountMap
  questions_by_intent: CountMap
  handoffs_by_trigger: CountMap
  blocked_attempts: number
  feedback: FeedbackStats
  avg_answer_ms: number | null
  models_used: CountMap
}

export interface ClaimsInsights {
  total: number
  denied: number
  denial_rate: number | null
  by_status: CountMap
  denials_by_reason: CountMap
}

export interface InsightsResponse {
  chat: ChatInsights
  claims: ClaimsInsights
  synthetic_data: boolean
}

export interface ChartData {
  name: string
  value: number
}

export interface ModelProvider {
  name: string
  model: string | null
  configured: boolean
  reachable: boolean | null
  detail: string | null
  last_ms: number | null
  runs: string
}

export interface LocalModel {
  name: string
  job?: string
  runs?: string
  state?: string
  detail?: string
  load_ms?: number
}

export interface ModelStatusResponse {
  privacy_mode: boolean
  main_order: string[]
  aux_order: string[]
  providers: ModelProvider[]
  local_models: LocalModel[]
}

export interface SentimentDay {
  day: string
  avg_frustration: number
  messages: number
}

export interface SentimentOverview {
  scored_messages: number
  conversations: number
  avg_frustration: number | null
  conversations_by_mood: { calm: number; tense: number; frustrated: number }
  frustration_handoffs: number
  by_day: SentimentDay[]
  synthetic_data: boolean
}

export interface ClaimsMonth {
  month: string
  claims: number
  denied: number
  allowed: number
  plan_paid: number
  member_paid: number
  denial_rate: number
}

export interface DenialReason {
  code: string
  reason: string | null
  denied: number
  rate: number | null
}

export interface TopProcedure {
  code: string
  description: string | null
  claims: number
  allowed: number
  plan_paid: number
}

export interface TopDiagnosis {
  code: string
  title: string | null
  claims: number
  allowed: number
}

export interface PaTurnaround {
  total: number
  by_status: CountMap
  decided: number
  open: number
  avg_days: number | null
  median_days: number | null
  max_days: number | null
  avg_days_by_outcome: Record<string, number>
}

export interface LatencyDay {
  day: string
  p50_ms: number | null
  answers: number
}

export interface AnalyticsResponse {
  claims: {
    by_month: ClaimsMonth[]
    denials_by_reason: DenialReason[]
    top_procedures: TopProcedure[]
    top_diagnoses: TopDiagnosis[]
    total_allowed: number
  }
  prior_auth: PaTurnaround
  chat: {
    latency: {
      answers: number
      p50_ms: number | null
      p95_ms: number | null
      by_day: LatencyDay[]
    }
    model_fallbacks: {
      primary: string | null
      llm_messages: number
      fallback_messages: number
      fallback_rate: number | null
      by_provider: CountMap
    }
  }
  synthetic_data: boolean
}
