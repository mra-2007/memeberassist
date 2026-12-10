import { ApiError, apiGet } from './api'
import type {
  User,
  LoginRequest,
  LoginResponse,
  DemoAccount,
} from '../types/auth'

export function getCsrfToken(): string {
  const cookie = document.cookie
    .split('; ')
    .find((item) => item.startsWith('ma_csrf='))

  return cookie ? decodeURIComponent(cookie.slice(8)) : ''
}

export async function apiPost<T>(
  path: string,
  body: unknown = {},
): Promise<T> {
  const response = await fetch(path, {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      'X-CSRF-Token': getCsrfToken(),
    },
    body: JSON.stringify(body),
  })

  if (!response.ok) {
    const data = await response.json().catch(() => null)

    throw new ApiError(
      response.status,
      typeof data?.detail === 'string'
        ? data.detail
        : 'Request failed. Please try again.',
    )
  }

  return (await response.json()) as T
}

export async function login(
  credentials: LoginRequest,
): Promise<LoginResponse> {
  return apiPost<LoginResponse>(
    '/api/auth/login',
    credentials,
  )
}

export async function logout(): Promise<void> {
  await apiPost<{ ok: boolean }>('/api/auth/logout')
}

export async function getCurrentUser(): Promise<User> {
  const response = await apiGet<{ user: User }>(
    '/api/auth/me',
  )
  return response.user
}

export async function getDemoAccounts(): Promise<DemoAccount[]> {
  const response = await apiGet<{ accounts: DemoAccount[] }>(
    '/api/auth/demo-accounts',
  )
  return response.accounts
}
