/** Shape of GET /api/member/glance ("My plan at a glance"). */

export interface GlanceMeter {
  limit: string
  used: string
  left: string
  percent: number
  met: boolean
}

export interface GlancePriorAuth {
  pa_id: string
  procedure: string
  procedure_code: string
  status: 'PENDING' | 'NEEDS_INFO'
  submitted: string | null
  days_waiting: number | null
  missing_items: string[]
}

export interface GlanceAppeal {
  claim_id: string
  procedure: string
  service_date: string
  amount: string
  denial_code: string
  denial_label: string
  deadline: string
  days_left: number
  window_days: number
  urgent: boolean
  letter_drafted: boolean
}

export interface GlanceRefill {
  drug_name: string
  last_fill: string
  next_due: string
  days_supply: number
  days_until_due: number
  status: 'overdue' | 'due_today' | 'due_soon' | 'upcoming'
}

export interface GlanceStep {
  kind: 'appeal' | 'prior_authorization' | 'refill' | 'deductible'
  tone: 'urgent' | 'normal'
  title: string
  ask: string
}

export interface PlanGlance {
  as_of: string
  plan: {
    name: string
    issuer: string
    metal_level: string
    plan_type: string
    year: number
    hsa_eligible: boolean
    source: string
  }
  balances: {
    available: boolean
    deductible: GlanceMeter | null
    out_of_pocket: GlanceMeter | null
    as_of: string | null
  }
  year_to_date: {
    claims: number
    paid: number
    pending: number
    denied: number
    billed: string
    plan_paid: string
    you_owe: string
  }
  prior_authorizations: GlancePriorAuth[]
  appeals: GlanceAppeal[]
  refills: GlanceRefill[]
  next_steps: GlanceStep[]
  is_synthetic: boolean
  notes: { appeal_deadline: string; refills: string }
}
