import { apiGet } from './api'

/** Cost what-if: database and Python arithmetic only, no AI. */

export interface WhatIfService {
  code: string
  name: string
  benefit: string
  benchmark: string
}

export interface WhatIfServices {
  services: WhatIfService[]
  max_visits: number
}

export interface WhatIfVisit {
  visit: number
  you_pay: string
  to_deductible: string
  plan_pays: string
  deductible_left_after: string
  oop_left_after: string
  oop_capped: boolean
}

export interface WhatIfResult {
  service: {
    code: string
    name: string
    benefit: string
    setting: string
    benchmark: string
    price_basis: string
  }
  plan: { name: string; year: number }
  rule: { text: string; kind: string; covered: boolean; network: string }
  price_per_visit: string
  price_is_benchmark: boolean
  visits: number
  start: { deductible_left: string; oop_left: string }
  series: WhatIfVisit[]
  total: { cost: string; you_pay: string; plan_pays: string }
  deductible_met_at_visit: number | null
  oop_reached_at_visit: number | null
  disclaimer: string
}

export function fetchWhatIfServices(signal?: AbortSignal): Promise<WhatIfServices> {
  return apiGet<WhatIfServices>('/api/member/what-if/services', signal)
}

export function fetchWhatIf(
  code: string,
  visits: number,
  price: number | null,
  signal?: AbortSignal,
): Promise<WhatIfResult> {
  const query = new URLSearchParams({ code, visits: String(visits) })
  if (price !== null) query.set('price', price.toFixed(2))
  return apiGet<WhatIfResult>(`/api/member/what-if?${query.toString()}`, signal)
}

/** Plan matchmaker: this year's claims re-priced under every plan on file. */
export interface PlanMatchRow {
  plan_id: string
  name: string
  issuer: string
  metal_level: string
  plan_type: string
  deductible: string
  oop_max: string
  hsa_eligible: boolean
  you_would_pay: string
  plan_would_pay: string
  claims_not_paid: number
  deductible_met: boolean
  oop_max_reached: boolean
  is_current: boolean
  difference: string
}

export interface PlanMatch {
  plan_year: number
  as_of: string
  claims_compared: number
  first_service: string
  last_service: string
  current_plan_id: string
  best_plan_id: string
  current_is_best: boolean
  saving: string
  plans: PlanMatchRow[]
  notes: string[]
}

export function fetchPlanMatch(signal?: AbortSignal): Promise<PlanMatch> {
  return apiGet<PlanMatch>('/api/member/plan-match', signal)
}
