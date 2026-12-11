export type UserRole = 'member' | 'provider' | 'agent' | 'admin'

export interface User {
  refill_alert_count?: number
  username: string
  display_name: string
  role: UserRole
  synthetic: boolean
  member_id?: string
  plan_name?: string | null
}

export interface LoginRequest {
  username: string
  password: string
}

export interface LoginResponse {
  user: User
  csrf_token: string
}

export interface DemoAccount {
  username: string
  display_name: string
  role: UserRole
}
