import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import {
  ShieldCheck,
  Eye,
  EyeOff,
  ArrowRight,
  HeartPulse,
  LockKeyhole,
  LoaderCircle,
  AlertCircle,
} from 'lucide-react'
import { getDemoAccounts } from '../lib/auth'
import type {
  DemoAccount,
  LoginRequest,
  User,
} from '../types/auth'

interface LoginProps {
  signIn: (credentials: LoginRequest) => Promise<User>
  error: string | null
}

export default function Login({ signIn, error }: LoginProps) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [accounts, setAccounts] = useState<DemoAccount[]>([])
  const [accountsUnavailable, setAccountsUnavailable] = useState(false)

  useEffect(() => {
    let active = true

    getDemoAccounts()
      .then((data) => {
        if (active) setAccounts(data)
      })
      .catch(() => {
        if (active) setAccountsUnavailable(true)
      })

    return () => {
      active = false
    }
  }, [])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()

    if (submitting) return

    setSubmitting(true)

    try {
      await signIn({ username: username.trim(), password })
      setPassword('')
    } catch {
      // Authentication errors are displayed through props.
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="min-h-screen bg-slate-50 lg:grid lg:grid-cols-2">

      <section className="flex flex-col justify-between bg-teal-950 p-8 text-white lg:min-h-screen lg:p-16">

        <div className="flex items-center gap-3">
          <div className="rounded-xl bg-teal-700 p-3">
            <HeartPulse size={28} aria-hidden="true" />
          </div>

          <div>
            <h1 className="text-2xl font-bold">MemberAssist</h1>
            <p className="text-sm text-teal-200">
              Intelligent healthcare assistance
            </p>
          </div>
        </div>

        <div className="my-12 max-w-lg">
          <span className="rounded-full border border-teal-700 px-4 py-2 text-xs font-medium text-teal-200">
            AI-POWERED MEMBER SUPPORT
          </span>

          <h2 className="mt-8 text-4xl font-bold leading-tight lg:text-5xl">
            Healthcare support,
            <span className="block text-teal-300">
              made simpler.
            </span>
          </h2>

          <p className="mt-6 text-lg leading-relaxed text-teal-100">
            Understand your benefits, navigate claims and
            access personalised healthcare guidance through
            one secure platform.
          </p>

          <div className="mt-10 flex items-center gap-3 text-teal-200">
            <ShieldCheck size={24} aria-hidden="true" />
            <span>Privacy-conscious member assistance</span>
          </div>

          <div className="mt-5 flex items-center gap-3 text-teal-200">
            <LockKeyhole size={24} aria-hidden="true" />
            <span>Role-based access and secure sessions</span>
          </div>
        </div>

        <p className="text-xs text-teal-300">
          Educational prototype · Synthetic demo data only
        </p>

      </section>

      <section className="flex items-center justify-center px-6 py-12">

        <div className="w-full max-w-md">

          <div className="mb-8">
            <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-800">
              Synthetic Data Demo
            </span>

            <h2 className="mt-5 text-3xl font-bold text-slate-900">
              Welcome back
            </h2>

            <p className="mt-2 text-slate-500">
              Sign in to access your MemberAssist workspace.
            </p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-5">

            <div>
              <label
                htmlFor="username"
                className="mb-2 block text-sm font-semibold text-slate-700"
              >
                Username
              </label>

              <input
                id="username"
                value={username}
                onChange={(event) => setUsername(event.target.value)}
                autoComplete="username"
                placeholder="Enter your username"
                maxLength={64}
                required
                className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-100"
              />
            </div>

            <div>
              <label
                htmlFor="password"
                className="mb-2 block text-sm font-semibold text-slate-700"
              >
                Password
              </label>

              <div className="relative">
                <input
                  id="password"
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  autoComplete="current-password"
                  placeholder="Enter your password"
                  maxLength={200}
                  required
                  className="w-full rounded-xl border border-slate-300 bg-white py-3 pl-4 pr-12 outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-100"
                />

                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  className="absolute right-4 top-3.5 text-slate-500"
                >
                  {showPassword ? <EyeOff size={20} /> : <Eye size={20} />}
                </button>
              </div>
            </div>

            {error && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-xl bg-red-50 p-4 text-sm text-red-700"
              >
                <AlertCircle size={18} className="shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={submitting || !username.trim() || !password}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-teal-700 py-3.5 font-semibold text-white transition hover:bg-teal-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submitting ? (
                <>
                  <LoaderCircle size={20} className="animate-spin" />
                  Signing in...
                </>
              ) : (
                <>
                  Sign in
                  <ArrowRight size={18} />
                </>
              )}
            </button>

          </form>

          <div className="mt-8 border-t border-slate-200 pt-6">

            <h3 className="text-sm font-semibold text-slate-700">
              Explore demo accounts
            </h3>

            <p className="mt-1 text-xs text-slate-500">
              Select an account to fill in its username.
            </p>

            <div className="mt-4 grid grid-cols-2 gap-3">

              {accounts.map((account) => (
                <button
                  key={account.username}
                  type="button"
                  onClick={() => setUsername(account.username)}
                  aria-pressed={username === account.username}
                  className={`rounded-xl border p-3 text-left transition hover:border-teal-600 hover:bg-teal-50 ${
                    username === account.username
                      ? 'border-teal-600 bg-teal-50'
                      : 'border-slate-200 bg-white'
                  }`}
                >
                  <span className="block text-sm font-semibold text-slate-800">
                    {account.display_name}
                  </span>

                  <span className="mt-1 block text-xs capitalize text-teal-700">
                    {account.role}
                  </span>
                </button>
              ))}

            </div>

            {accountsUnavailable && (
              <p role="status" className="mt-2 text-sm text-slate-500">
                Demo accounts are temporarily unavailable.
              </p>
            )}

          </div>

          <p className="mt-8 text-center text-xs text-slate-400">
            MemberAssist · AI Healthcare Prototype
          </p>

        </div>

      </section>

    </main>
  )
}
