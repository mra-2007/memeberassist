import { useState, useEffect, useCallback } from 'react'
import {
  login as apiLogin,
  logout as apiLogout,
  getCurrentUser,
} from '../lib/auth'
import { ApiError } from '../lib/api'
import type { User, LoginRequest } from '../types/auth'

export function useAuth() {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let active = true

    getCurrentUser()
      .then((currentUser) => {
        if (active) setUser(currentUser)
      })
      .catch((err: unknown) => {
        if (!active) return

        setUser(null)

        if (!(err instanceof ApiError && err.status === 401)) {
          setError('Unable to connect to the server. Please try again.')
        }
      })
      .finally(() => {
        if (active) setLoading(false)
      })

    return () => {
      active = false
    }
  }, [])

  const refreshUser = useCallback(async () => {
    setLoading(true)
    setError(null)

    try {
      const currentUser = await getCurrentUser()
      setUser(currentUser)
    } catch (err) {
      setUser(null)

      if (!(err instanceof ApiError && err.status === 401)) {
        setError('Unable to connect to the server. Please try again.')
      }
    } finally {
      setLoading(false)
    }
  }, [])

  async function signIn(credentials: LoginRequest): Promise<User> {
    setError(null)

    try {
      const response = await apiLogin(credentials)
      setUser(response.user)
      return response.user
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Unable to sign in. Please try again.',
      )
      throw err
    }
  }

  async function signOut(): Promise<void> {
    setError(null)

    try {
      await apiLogout()
      setUser(null)
    } catch (err) {
      setError('Unable to sign out. Please try again.')
      throw err
    }
  }

  return {
    user,
    loading,
    error,
    signIn,
    signOut,
    refreshUser,
    isAuthenticated: user !== null,
  }
}
