import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'motion/react'
import {
  Eye,
  EyeOff,
  ArrowRight,
  LoaderCircle,
  AlertCircle,
  UserRound,
  Stethoscope,
  Headphones,
  LayoutDashboard,
  BookOpenCheck,
  LockKeyhole,
  HeartHandshake,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { getDemoAccounts } from '../lib/auth'
import type { DemoAccount, LoginRequest, User, UserRole } from '../types/auth'
import { LogoMark, Wordmark } from '../components/ui/Logo'
import { SyntheticDataBadge } from '../components/SyntheticDataBadge'
import { trackSpotlight } from '../components/ui/spotlight'

const PHRASES = [
  'understand your coverage.',
  'make sense of a claim.',
  'know what you will pay.',
  'reach a real person.',
]

const HEADLINE = ['One', 'secure', 'place', 'to']

const PROMISES: { icon: LucideIcon; title: string; text: string }[] = [
  {
    icon: BookOpenCheck,
    title: 'Answers from your plan',
    text: 'Every answer cites the plan document it came from.',
  },
  {
    icon: LockKeyhole,
    title: 'Private by design',
    text: 'Your name and member ID are hidden before any AI sees a question.',
  },
  {
    icon: HeartHandshake,
    title: 'A person when you need one',
    text: 'Hand the conversation to a member advocate at any time.',
  },
]

const ROLE_ICON: Record<UserRole, LucideIcon> = {
  member: UserRound,
  provider: Stethoscope,
  agent: Headphones,
  admin: LayoutDashboard,
}

/** Cross-fades through what the assistant helps with; static when motion is reduced. */
function RotatingPhrase() {
  const reduce = useReducedMotion()
  const [index, setIndex] = useState(0)

  useEffect(() => {
    if (reduce) return
    const timer = window.setInterval(() => setIndex((value) => (value + 1) % PHRASES.length), 3200)
    return () => window.clearInterval(timer)
  }, [reduce])

  return (
    <span className="relative block">
      {/* A plain span can't carry aria-label; screen readers get every phrase once here. */}
      <span className="sr-only">{PHRASES.join(' ')}</span>
      <AnimatePresence mode="wait" initial={false}>
        <motion.span
          key={index}
          aria-hidden="true"
          className="block"
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -12 }}
          transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
        >
          <span className="text-tideline">{PHRASES[index]}</span>
          <motion.span
            className="gold-rule mt-2 w-40 sm:w-56"
            initial={{ scaleX: 0, opacity: 0 }}
            animate={{ scaleX: 1, opacity: 1 }}
            transition={{ delay: 0.25, duration: 0.9, ease: [0.16, 1, 0.3, 1] }}
          />
        </motion.span>
      </AnimatePresence>
    </span>
  )
}

/** Three plain-language promises to the member. */
function Promises() {
  return (
    <ul className="grid gap-3 sm:grid-cols-3">
      {PROMISES.map(({ icon: Icon, title, text }, index) => (
        <motion.li
          key={title}
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.5 + index * 0.08, duration: 0.6, ease: [0.16, 1, 0.3, 1] }}
          whileHover={{ y: -4 }}
          className="panel interactive group p-4"
        >
          <span className="flex size-9 items-center justify-center rounded-full bg-tide-400/10 text-tide-300 transition duration-500 group-hover:-rotate-6 group-hover:scale-110 group-hover:bg-tide-300 group-hover:text-abyss-850">
            <Icon size={17} aria-hidden="true" />
          </span>
          <p className="mt-3 text-sm font-semibold text-ink-50">{title}</p>
          <p className="mt-1 text-[0.8rem] leading-relaxed text-ink-300">{text}</p>
        </motion.li>
      ))}
    </ul>
  )
}

const rise = {
  hidden: { opacity: 0, y: 18 },
  show: (i: number) => ({
    opacity: 1,
    y: 0,
    transition: { delay: 0.08 * i, duration: 0.6, ease: [0.16, 1, 0.3, 1] as const },
  }),
}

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
    <main className="relative min-h-screen lg:grid lg:grid-cols-[1.15fr_1fr]">
      <section className="relative flex flex-col justify-between gap-10 overflow-hidden p-7 lg:min-h-screen lg:p-14">
        <motion.div
          custom={0}
          variants={rise}
          initial="hidden"
          animate="show"
          className="flex items-center gap-3"
        >
          <LogoMark size={46} />
          <Wordmark subtitle="Secure member assistance" />
        </motion.div>

        <div className="max-w-2xl">
          <motion.p
            custom={1}
            variants={rise}
            initial="hidden"
            animate="show"
            className="eyebrow !text-tide-300"
          >
            Health-insurance assistant · built secure by design
          </motion.p>

          <motion.h1
            custom={2}
            variants={rise}
            initial="hidden"
            animate="show"
            className="display mt-5 text-4xl font-bold leading-[1.05] text-ink-50 sm:text-5xl xl:text-6xl"
          >
            <span className="sr-only">One secure place to</span>
            <span aria-hidden="true">
              {HEADLINE.map((word, index) => (
                <motion.span
                  key={word}
                  className="mr-[0.25em] inline-block"
                  initial={{ opacity: 0, y: '0.45em' }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: 0.2 + index * 0.07, duration: 0.7, ease: [0.16, 1, 0.3, 1] }}
                >
                  {word}
                </motion.span>
              ))}
            </span>
            <span className="block min-h-[2.2em] sm:min-h-[1.1em]">
              <RotatingPhrase />
            </span>
          </motion.h1>

          <motion.p
            custom={3}
            variants={rise}
            initial="hidden"
            animate="show"
            className="mt-6 max-w-xl text-base leading-relaxed text-ink-300 lg:text-lg"
          >
            Coverage, claims and costs explained in plain language, grounded in your plan documents,
            and handed to a person whenever the assistant can&apos;t help.
          </motion.p>

          <motion.div custom={4} variants={rise} initial="hidden" animate="show" className="mt-10">
            <Promises />
          </motion.div>
        </div>

        <motion.p custom={5} variants={rise} initial="hidden" animate="show" className="eyebrow">
          Educational prototype · Synthetic demo data only
        </motion.p>
      </section>

      <section className="relative flex items-center justify-center px-5 pb-14 lg:px-10 lg:py-12">
        <motion.div
          initial={{ opacity: 0, y: 30, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ delay: 0.25, duration: 0.8, ease: [0.16, 1, 0.3, 1] }}
          className="panel spotlight card-hairline w-full max-w-md p-7 sm:p-9"
          onPointerMove={trackSpotlight}
        >
          <div className="mb-8">
            <SyntheticDataBadge />
            <h2 className="display mt-5 text-3xl font-bold text-ink-50">Welcome back</h2>
            <p className="mt-2 text-sm text-ink-300">Sign in to your MemberAssist workspace.</p>
          </div>

          <form onSubmit={handleSubmit} className="space-y-5">
            <div>
              <label htmlFor="username" className="eyebrow mb-2 block !text-ink-200">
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
                className="field px-4 py-3.5 text-sm"
              />
            </div>

            <div>
              <label htmlFor="password" className="eyebrow mb-2 block !text-ink-200">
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
                  className="field py-3.5 pl-4 pr-12 text-sm"
                />

                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  className="absolute right-3 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-ink-400 transition hover:bg-white/5 hover:text-tide-200"
                >
                  {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </div>

            <AnimatePresence>
              {error && (
                <motion.div
                  role="alert"
                  initial={{ opacity: 0, height: 0, x: 0 }}
                  animate={{ opacity: 1, height: 'auto', x: [0, -8, 8, -5, 5, 0] }}
                  exit={{ opacity: 0, height: 0 }}
                  transition={{ duration: 0.45 }}
                  className="flex items-start gap-2 overflow-hidden rounded-xl border border-ember-400/30 bg-ember-500/10 p-3.5 text-sm text-ember-300"
                >
                  <AlertCircle size={18} className="shrink-0" />
                  <span>{error}</span>
                </motion.div>
              )}
            </AnimatePresence>

            <button
              type="submit"
              disabled={submitting || !username.trim() || !password}
              className="btn-primary w-full py-3.5 text-sm"
            >
              {submitting ? (
                <>
                  <LoaderCircle size={19} className="animate-spin" />
                  Verifying securely…
                </>
              ) : (
                <>
                  Sign in
                  <ArrowRight size={18} className="nudge" />
                </>
              )}
            </button>
          </form>

          <div className="mt-8 border-t border-white/[0.07] pt-6">
            <div className="flex items-baseline justify-between">
              <h3 className="text-sm font-semibold text-ink-100">Demo accounts</h3>
              <p className="text-xs text-ink-400">Pick one to fill its username</p>
            </div>

            <div className="mt-4 grid grid-cols-2 gap-2.5">
              {accounts.map((account, index) => {
                const Icon = ROLE_ICON[account.role] ?? UserRound
                const picked = username === account.username
                return (
                  <motion.button
                    key={account.username}
                    type="button"
                    onClick={() => setUsername(account.username)}
                    aria-pressed={picked}
                    initial={{ opacity: 0, y: 12 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: 0.5 + index * 0.05 }}
                    whileHover={{ y: -2 }}
                    whileTap={{ scale: 0.97 }}
                    className={`group relative flex items-center gap-3 overflow-hidden rounded-xl border p-3 text-left transition-colors ${
                      picked
                        ? 'border-tide-300/60'
                        : 'border-white/[0.07] bg-white/[0.02] hover:border-tide-300/35'
                    }`}
                  >
                    {picked && (
                      <motion.span
                        layoutId="picked-account"
                        aria-hidden="true"
                        className="absolute inset-0 bg-tide-400/10"
                        transition={{ type: 'spring', stiffness: 380, damping: 32 }}
                      />
                    )}
                    <span
                      className={`relative flex size-8 shrink-0 items-center justify-center rounded-lg transition-colors ${
                        picked
                          ? 'bg-tide-300 text-abyss-950'
                          : 'bg-white/[0.05] text-tide-300 group-hover:bg-tide-400/15'
                      }`}
                    >
                      <Icon size={16} aria-hidden="true" />
                    </span>
                    <span className="relative min-w-0">
                      <span className="block truncate text-[0.8rem] font-semibold text-ink-100">
                        {account.display_name}
                      </span>
                      <span className="block text-[0.7rem] capitalize text-ink-400">
                        {account.role}
                      </span>
                    </span>
                  </motion.button>
                )
              })}
            </div>

            {accountsUnavailable && (
              <p role="status" className="mt-2 text-sm text-ink-400">
                Demo accounts are temporarily unavailable.
              </p>
            )}
          </div>
        </motion.div>
      </section>
    </main>
  )
}
