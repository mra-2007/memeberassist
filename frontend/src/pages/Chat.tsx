import RefillCards from '../components/RefillCards'
import ProviderCards from '../components/ProviderCards'
import SourceCitation from '../components/SourceCitation'
import CitedText from '../components/CitedText'
import SourcePanel from '../components/SourcePanel'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import type { FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { AnimatePresence, motion } from 'motion/react'
import {
  Plus,
  Send,
  Square,
  UserRound,
  ThumbsUp,
  ThumbsDown,
  Headphones,
  ShieldCheck,
  ShieldAlert,
  AlertCircle,
  LoaderCircle,
  Mic,
  MicOff,
  Stethoscope,
  Receipt,
  Pill,
  Wallet,
  FileSearch,
  ScrollText,
  ChevronsDown,
  BadgeCheck,
  Gauge,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useChat } from '../hooks/useChat'
import { useVoiceInput } from '../hooks/useVoiceInput'
import StatementUpload from '../components/StatementUpload'
import AgentReplies from '../components/AgentReplies'
import SuggestionChips from '../components/SuggestionChips'
import DownloadLinks from '../components/DownloadLinks'
import PrivacyReceipt from '../components/PrivacyReceipt'
import SecurityPanel from '../components/SecurityPanel'
import AppHeader from '../components/ui/AppHeader'
import { LogoMark } from '../components/ui/Logo'
import ThinkingIndicator from '../components/ui/ThinkingIndicator'
import { trackSpotlight } from '../components/ui/spotlight'
import type { User } from '../types/auth'

interface ChatProps {
  user: User
  signOut: () => Promise<void>
  error: string | null
}

const suggestions: { text: string; icon: LucideIcon }[] = [
  { text: 'Is an MRI covered under my plan?', icon: Stethoscope },
  { text: 'What is my remaining deductible?', icon: Wallet },
  { text: 'Can you explain my claim status?', icon: Receipt },
  { text: 'What are my prescription benefits?', icon: Pill },
]

const providerSuggestions: { text: string; icon: LucideIcon }[] = [
  { text: 'What are the prior authorization requirements for an MRI?', icon: BadgeCheck },
  { text: 'How do I understand a claim denial reason?', icon: FileSearch },
  { text: 'Explain CPT and ICD-10 codes.', icon: ScrollText },
  { text: 'Where can I find coverage policy documents?', icon: Stethoscope },
]

const ease = [0.16, 1, 0.3, 1] as const

export default function Chat({ user, signOut, error: authError }: ChatProps) {
  const chat = useChat()
  const [input, setInput] = useState('')
  const [showSecurity, setShowSecurity] = useState(false)
  const [citation, setCitation] = useState<{ messageId: string; label: string } | null>(null)
  const closeCitation = useCallback(() => setCitation(null), [])
  const bottomRef = useRef<HTMLDivElement>(null)
  const navigate = useNavigate()
  const location = useLocation()
  const askedFromPlan = useRef<string | null>(null)

  const busy = chat.loading || chat.actionPending

  const speech = useVoiceInput((transcript) => {
    setInput((previous) => `${previous.trim()} ${transcript}`.trim().slice(0, 8000))
  })

  useEffect(() => {
    bottomRef.current?.scrollIntoView({
      behavior: 'auto',
      block: 'end',
    })
  }, [chat.messages, chat.stage])

  // A "next step" on the plan-at-a-glance page opens the chat with its question.
  // The timer lets React's development double-mount cancel the first attempt.
  useEffect(() => {
    const ask = (location.state as { ask?: unknown } | null)?.ask
    if (typeof ask !== 'string' || !ask.trim() || askedFromPlan.current === location.key) return
    const timer = window.setTimeout(() => {
      askedFromPlan.current = location.key
      navigate('/chat', { replace: true, state: null })
      void chat.sendMessage(ask.slice(0, 8000))
    }, 0)
    return () => window.clearTimeout(timer)
  }, [location.state, location.key, navigate, chat])

  function send(text: string) {
    if (!text.trim() || busy) return
    speech.cancel()
    setInput('')
    void chat.sendMessage(text)
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    send(input)
  }

  const lastId = chat.messages[chat.messages.length - 1]?.id
  const firstName = user.display_name.split(/\s+/)[0] ?? user.display_name

  return (
    <main className="flex h-dvh flex-col overflow-hidden">
      <AppHeader
        subtitle={user.role === 'provider' ? 'Provider workspace' : 'Member workspace'}
        displayName={user.display_name}
        role={user.role}
        onSignOut={() => {
          speech.cancel()
          void signOut().catch(() => undefined)
        }}
        actions={
          <>
            {user.role === 'member' && (
              <Link to="/red-team" className="btn-ghost px-3 py-2 text-xs">
                <ShieldAlert size={15} aria-hidden="true" />
                Red team
              </Link>
            )}
            <button
              type="button"
              aria-expanded={showSecurity}
              onClick={() => setShowSecurity(!showSecurity)}
              className={`btn-ghost px-3 py-2 text-xs ${
                showSecurity ? '!border-tide-300/60 !bg-tide-400/10 !text-tide-200' : ''
              }`}
            >
              <ShieldCheck size={15} aria-hidden="true" />
              Security view
              <span
                aria-hidden="true"
                className={`size-1.5 rounded-full transition-colors ${
                  chat.latestResponse ? 'bg-kelp-400' : 'bg-ink-500'
                }`}
              />
            </button>
          </>
        }
      />

      <AnimatePresence>
        {user.role === 'member' && (user.refill_alert_count ?? 0) > 0 && (
          <motion.section
            aria-label="Medication refill reminder"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            transition={{ delay: 0.4, duration: 0.5, ease }}
            className="relative z-10 overflow-hidden border-b border-signal-400/20 bg-gradient-to-r from-signal-400/[0.12] via-signal-400/[0.05] to-transparent"
          >
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 lg:px-6">
              <div className="flex items-center gap-2.5 text-sm text-signal-200">
                <span className="relative flex size-2.5">
                  <span className="absolute inset-0 animate-ping rounded-full bg-signal-400/70" />
                  <span className="relative size-2.5 rounded-full bg-signal-400" />
                </span>
                <Pill size={16} aria-hidden="true" />
                <span>
                  Medication refill reminder: {user.refill_alert_count} overdue or due within 7
                  days.
                </span>
              </div>

              <button
                type="button"
                disabled={busy}
                onClick={() => send('When are my medication refills due?')}
                className="btn-ghost !border-signal-400/40 px-3 py-1.5 text-xs !text-signal-200 hover:!bg-signal-400/10"
              >
                View refill schedule
              </button>
            </div>
          </motion.section>
        )}
      </AnimatePresence>

      <div className="relative z-10 flex min-h-0 flex-1 flex-col lg:flex-row">
        <motion.aside
          initial={{ opacity: 0, x: -20 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ delay: 0.1, duration: 0.6, ease }}
          className="flex shrink-0 flex-wrap gap-2 border-b border-white/[0.06] bg-abyss-900/40 p-2 backdrop-blur-md lg:w-64 lg:flex-col lg:flex-nowrap lg:gap-3 lg:border-b-0 lg:border-r lg:p-4 xl:w-72"
        >
          <button
            type="button"
            disabled={chat.actionPending}
            onClick={() => {
              speech.cancel()
              chat.newChat()
              setInput('')
            }}
            className="btn-primary px-4 py-3 text-sm"
          >
            <Plus size={18} aria-hidden="true" />
            New conversation
          </button>

          {user.role === 'member' && (
            <button
              type="button"
              onClick={() => navigate('/plan')}
              className="btn-ghost px-4 py-3 text-sm"
            >
              <Gauge size={18} aria-hidden="true" />
              My plan at a glance
            </button>
          )}

          <div className="panel spotlight hidden p-4 lg:block" onPointerMove={trackSpotlight}>
            <p className="eyebrow flex items-center gap-2">
              <UserRound size={13} aria-hidden="true" />
              Your profile
            </p>

            <p className="display mt-3 text-base font-semibold text-ink-50">{user.display_name}</p>

            <p className="mt-0.5 text-xs capitalize text-ink-400">{user.role}</p>

            {user.member_id && (
              <div className="mt-3 rounded-lg border border-white/[0.06] bg-abyss-950/50 px-2.5 py-2">
                <p className="text-[0.7rem] text-ink-400">Member ID</p>
                <p className="font-mono text-xs text-ink-100">{user.member_id}</p>
              </div>
            )}

            {user.plan_name && (
              <p className="mt-3 flex items-start gap-2 text-sm font-medium text-tide-200">
                <BadgeCheck
                  size={16}
                  className="mt-0.5 shrink-0 text-tide-300"
                  aria-hidden="true"
                />
                {user.plan_name}
              </p>
            )}
          </div>

          <div className="hidden overflow-hidden rounded-[1.25rem] border border-kelp-400/20 bg-gradient-to-br from-kelp-500/[0.12] to-transparent p-4 lg:block">
            <div className="flex items-center gap-2 text-sm font-semibold text-kelp-300">
              <span className="relative flex">
                <ShieldCheck size={18} aria-hidden="true" />
              </span>
              Privacy first
            </div>
            <p className="mt-2 text-xs leading-relaxed text-ink-300">
              This educational prototype uses synthetic healthcare information only. Identity data
              is masked before any AI model sees your question.
            </p>
          </div>

          <button
            type="button"
            disabled={busy || chat.handoffId !== null}
            onClick={() => void chat.talkToPerson()}
            className="btn-ghost px-4 py-3 text-sm lg:mt-auto"
          >
            <Headphones size={18} aria-hidden="true" />
            {chat.handoffId !== null ? 'Assistance requested' : 'Talk to a person'}
          </button>
        </motion.aside>

        <section className="flex min-h-0 min-w-0 flex-1 flex-col">
          <div className="flex-1 overflow-y-auto px-4 py-6 lg:px-10">
            <div className="mx-auto max-w-3xl">
              <AnimatePresence mode="wait">
                {chat.messages.length === 0 && (
                  <motion.div
                    key="empty"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0, y: -16, transition: { duration: 0.25 } }}
                    className="py-8 text-center lg:py-14"
                  >
                    <motion.div
                      initial={{ scale: 0.6, opacity: 0 }}
                      animate={{ scale: 1, opacity: 1 }}
                      transition={{ duration: 0.8, ease }}
                      className="relative mx-auto flex size-28 items-center justify-center"
                    >
                      <span className="halo-breathe absolute inset-2 rounded-full bg-gradient-to-b from-tide-400/[0.12] to-signal-400/[0.08]" />
                      <span className="halo-breathe-delayed absolute inset-2 rounded-full border border-tide-400/20" />
                      <span className="absolute inset-2 rounded-full border border-tide-400/15" />
                      <span className="float-gentle relative">
                        <LogoMark size={56} />
                      </span>
                    </motion.div>

                    <motion.p
                      initial={{ opacity: 0, y: 10 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ delay: 0.15, duration: 0.6, ease }}
                      className="eyebrow mt-7 !text-tide-300"
                    >
                      Hello, {firstName}
                    </motion.p>
                    <motion.span
                      aria-hidden="true"
                      className="gold-rule mx-auto mt-3 w-16"
                      initial={{ scaleX: 0, opacity: 0 }}
                      animate={{ scaleX: 1, opacity: 1 }}
                      transition={{ delay: 0.5, duration: 0.9, ease }}
                    />

                    <motion.h2
                      initial={{ opacity: 0, y: 14 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ delay: 0.22, duration: 0.7, ease }}
                      className="display mt-3 text-3xl font-bold text-ink-50 sm:text-4xl"
                    >
                      {user.role === 'provider' ? (
                        <>
                          How can we support <span className="text-tideline">your practice?</span>
                        </>
                      ) : (
                        <>
                          How can I <span className="text-tideline">help you today?</span>
                        </>
                      )}
                    </motion.h2>

                    <motion.p
                      initial={{ opacity: 0, y: 14 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ delay: 0.3, duration: 0.7, ease }}
                      className="mx-auto mt-3 max-w-lg text-sm leading-relaxed text-ink-300"
                    >
                      {user.role === 'provider'
                        ? 'Explore coverage policies, authorization requirements, procedure codes and claims guidance.'
                        : 'Ask about your healthcare coverage, benefits, claims or plan documents.'}
                    </motion.p>

                    <div className="mt-9 grid gap-3 sm:grid-cols-2">
                      {(user.role === 'provider' ? providerSuggestions : suggestions).map(
                        ({ text, icon: Icon }, index) => (
                          <motion.button
                            key={text}
                            type="button"
                            disabled={busy}
                            onClick={() => send(text)}
                            onPointerMove={trackSpotlight}
                            initial={{ opacity: 0, y: 18 }}
                            animate={{ opacity: 1, y: 0 }}
                            transition={{ delay: 0.38 + index * 0.07, duration: 0.6, ease }}
                            whileHover={{ y: -3 }}
                            whileTap={{ scale: 0.98 }}
                            className="panel spotlight interactive group flex items-center gap-3.5 p-4 text-left text-sm text-ink-200 disabled:opacity-50"
                          >
                            <span className="flex size-10 shrink-0 items-center justify-center rounded-xl border border-tide-300/20 bg-tide-400/10 text-tide-300 transition duration-500 group-hover:-rotate-6 group-hover:scale-110 group-hover:bg-tide-300 group-hover:text-abyss-850">
                              <Icon size={18} aria-hidden="true" />
                            </span>
                            <span className="flex-1">{text}</span>
                            <Send
                              size={15}
                              aria-hidden="true"
                              className="shrink-0 -translate-x-2 text-tide-300 opacity-0 transition group-hover:translate-x-0 group-hover:opacity-100"
                            />
                          </motion.button>
                        ),
                      )}
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>

              <div className="space-y-7">
                {chat.messages.map((message) => {
                  const mine = message.role === 'user'
                  const streaming =
                    !mine && chat.loading && message.id === lastId && !message.response
                  return (
                    <motion.article
                      key={message.id}
                      initial={{ opacity: 0, y: 16, scale: 0.98 }}
                      animate={{ opacity: 1, y: 0, scale: 1 }}
                      transition={{ duration: 0.45, ease }}
                      className={`flex gap-3 ${mine ? 'flex-row-reverse' : ''}`}
                    >
                      {mine ? (
                        <div className="flex size-9 shrink-0 items-center justify-center rounded-xl border border-white/10 bg-abyss-700 text-ink-200">
                          <UserRound size={18} aria-hidden="true" />
                        </div>
                      ) : (
                        <LogoMark size={36} animate={false} />
                      )}

                      <div
                        className={`min-w-0 max-w-[85%] ${mine ? 'flex flex-col items-end' : ''}`}
                      >
                        <p className={`eyebrow mb-1.5 ${mine ? 'text-right' : ''}`}>
                          {mine ? 'You' : 'MemberAssist'}
                        </p>

                        <div
                          className={`whitespace-pre-wrap break-words rounded-2xl px-4 py-3 text-[0.92rem] leading-relaxed ${
                            mine
                              ? 'rounded-tr-md border border-tide-300/25 bg-gradient-to-br from-tide-700 to-[#08462e] text-[#f7f5f0]'
                              : `rounded-tl-md border bg-abyss-850/80 text-ink-100 backdrop-blur-md ${
                                  message.failed ? 'border-ember-400/30' : 'border-white/[0.07]'
                                }`
                          }`}
                        >
                          {message.text ? (
                            <>
                              {message.response ? (
                                <CitedText
                                  text={message.text}
                                  sources={message.response.sources}
                                  activeLabel={
                                    citation?.messageId === message.id ? citation.label : null
                                  }
                                  onOpen={(label) => setCitation({ messageId: message.id, label })}
                                />
                              ) : (
                                message.text
                              )}
                              {streaming && (
                                <span
                                  aria-hidden="true"
                                  className="ml-0.5 inline-block h-[1.05em] w-[7px] translate-y-[0.18em] animate-caret rounded-[2px] bg-tide-300"
                                />
                              )}
                            </>
                          ) : (
                            <ThinkingIndicator stage={chat.stage} />
                          )}
                        </div>

                        {message.response?.path === 'answered' && message.response.refills && (
                          <RefillCards refills={message.response.refills} />
                        )}
                        {message.response?.path === 'answered' && message.response.providers && (
                          <ProviderCards providers={message.response.providers} />
                        )}

                        {message.response && message.response.sources.length > 0 && (
                          <motion.div
                            initial={{ opacity: 0, y: 8 }}
                            animate={{ opacity: 1, y: 0 }}
                            transition={{ delay: 0.15, duration: 0.4 }}
                            className="mt-3"
                          >
                            <p className="eyebrow mb-2">Sources</p>

                            <div className="flex flex-wrap gap-2">
                              {message.response.sources.map((source, index) => (
                                <SourceCitation
                                  key={`${source.label}-${index}`}
                                  source={source}
                                  active={
                                    citation?.messageId === message.id &&
                                    citation.label === source.label
                                  }
                                  onOpen={(label) => setCitation({ messageId: message.id, label })}
                                />
                              ))}
                            </div>
                          </motion.div>
                        )}

                        {message.response?.message_id != null && (
                          <motion.div
                            initial={{ opacity: 0 }}
                            animate={{ opacity: 1 }}
                            transition={{ delay: 0.25 }}
                            className="mt-2.5 flex flex-wrap items-center gap-1.5"
                          >
                            <motion.button
                              type="button"
                              aria-label="Helpful answer"
                              aria-pressed={message.rating === 1}
                              disabled={busy}
                              whileTap={{ scale: 0.85 }}
                              animate={message.rating === 1 ? { scale: [1, 1.25, 1] } : {}}
                              onClick={() => void chat.rateMessage(message.id, 1)}
                              className={`rounded-lg border p-2 transition disabled:opacity-50 ${
                                message.rating === 1
                                  ? 'border-kelp-400/40 bg-kelp-500/15 text-kelp-300'
                                  : 'border-transparent text-ink-400 hover:border-white/10 hover:bg-white/5 hover:text-kelp-300'
                              }`}
                            >
                              <ThumbsUp size={15} />
                            </motion.button>

                            <motion.button
                              type="button"
                              aria-label="Unhelpful answer"
                              aria-pressed={message.rating === -1}
                              disabled={busy}
                              whileTap={{ scale: 0.85 }}
                              animate={message.rating === -1 ? { scale: [1, 1.25, 1] } : {}}
                              onClick={() => void chat.rateMessage(message.id, -1)}
                              className={`rounded-lg border p-2 transition disabled:opacity-50 ${
                                message.rating === -1
                                  ? 'border-ember-400/40 bg-ember-500/15 text-ember-300'
                                  : 'border-transparent text-ink-400 hover:border-white/10 hover:bg-white/5 hover:text-ember-300'
                              }`}
                            >
                              <ThumbsDown size={15} />
                            </motion.button>

                            {message.response.can_expand &&
                              message.response === chat.latestResponse && (
                                <button
                                  type="button"
                                  disabled={busy}
                                  onClick={() => void chat.tellMeMore()}
                                  className="btn-ghost ml-1 px-3 py-1.5 text-xs"
                                >
                                  <ChevronsDown size={14} aria-hidden="true" />
                                  Tell me more
                                </button>
                              )}
                          </motion.div>
                        )}

                        {message.response?.offer_human && chat.handoffId === null && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void chat.talkToPerson()}
                            className="btn-ghost mt-3 px-3 py-2 text-xs"
                          >
                            <Headphones size={15} aria-hidden="true" />
                            Talk to a person
                          </button>
                        )}

                        <DownloadLinks response={message.response} />
                        <PrivacyReceipt response={message.response} />

                        {message.response && message.response === chat.latestResponse && (
                          <SuggestionChips
                            response={message.response}
                            disabled={busy}
                            onPick={send}
                          />
                        )}
                      </div>
                    </motion.article>
                  )
                })}
              </div>

              <AnimatePresence>
                {chat.handoffId !== null && (
                  <motion.div
                    role="status"
                    initial={{ opacity: 0, y: 12, scale: 0.97 }}
                    animate={{ opacity: 1, y: 0, scale: 1 }}
                    exit={{ opacity: 0 }}
                    transition={{ duration: 0.5, ease }}
                    className="mt-6 flex items-start gap-3 rounded-2xl border border-kelp-400/30 bg-gradient-to-r from-kelp-500/15 to-kelp-500/[0.03] p-4 text-sm text-kelp-300"
                  >
                    <span className="relative mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full bg-kelp-400/20">
                      <Headphones size={16} aria-hidden="true" />
                    </span>
                    <div>
                      <p className="font-semibold text-ink-50">
                        {chat.handoffNotice ||
                          'Your conversation has been referred to a human agent.'}
                      </p>
                      <p className="mt-1 text-xs">Reference: #{chat.handoffId}</p>
                      <AgentReplies conversationId={chat.conversationId} />
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>

              <div ref={bottomRef} />
            </div>
          </div>

          <div className="relative border-t border-white/[0.06] bg-abyss-900/50 p-3 backdrop-blur-xl sm:p-4">
            <div className="mx-auto max-w-3xl">
              <AnimatePresence>
                {(chat.error || authError) && (
                  <motion.div
                    role="alert"
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0 }}
                    className="mb-3 flex items-start gap-2 rounded-xl border border-ember-400/30 bg-ember-500/10 p-3 text-sm text-ember-300"
                  >
                    <AlertCircle size={18} className="shrink-0" />
                    {chat.error || authError}
                  </motion.div>
                )}
              </AnimatePresence>

              {speech.error && (
                <div
                  role="alert"
                  className="mb-3 rounded-xl border border-signal-400/30 bg-signal-400/10 p-3 text-xs text-signal-200"
                >
                  {speech.error}
                </div>
              )}

              {speech.listening && (
                <div
                  role="status"
                  className="mb-3 flex items-center gap-3 rounded-xl border border-tide-300/25 bg-tide-400/10 p-3 text-xs font-medium text-tide-200"
                >
                  <span className="flex items-center gap-[3px]" aria-hidden="true">
                    {[0, 1, 2, 3, 4].map((bar) => (
                      <motion.span
                        key={bar}
                        className="w-[3px] rounded-full bg-ember-400"
                        animate={{ height: [4, 14, 4] }}
                        transition={{
                          duration: 0.7,
                          repeat: Infinity,
                          delay: bar * 0.1,
                        }}
                        style={{ height: 4 }}
                      />
                    ))}
                  </span>
                  Listening… Speak your synthetic demo question, then press the mic again.
                </div>
              )}

              {speech.transcribing && (
                <div
                  role="status"
                  className="mb-3 flex items-center gap-3 rounded-xl border border-tide-300/25 bg-tide-400/10 p-3 text-xs font-medium text-tide-200"
                >
                  <LoaderCircle size={14} className="animate-spin" />
                  Transcribing on our server… Check the text before you send it.
                </div>
              )}

              <form
                onSubmit={handleSubmit}
                className="orbit-border flex items-end gap-2 rounded-2xl border border-white/10 bg-abyss-850/90 p-2.5 shadow-[0_20px_60px_-25px_rgba(0,0,0,0.9)] transition-colors focus-within:border-transparent"
              >
                <textarea
                  aria-label="Your question"
                  value={input}
                  onChange={(event) => setInput(event.target.value)}
                  onKeyDown={(event) => {
                    if (
                      event.key === 'Enter' &&
                      !event.shiftKey &&
                      !event.nativeEvent.isComposing
                    ) {
                      event.preventDefault()
                      send(input)
                    }
                  }}
                  placeholder={
                    user.role === 'provider'
                      ? 'Ask about coverage policies or claims...'
                      : 'Ask about your healthcare benefits...'
                  }
                  rows={2}
                  maxLength={8000}
                  className="min-w-0 flex-1 resize-none bg-transparent p-2 text-sm text-ink-50 outline-none placeholder:text-ink-500 focus-visible:outline-none"
                />

                {user.role === 'member' && (
                  <StatementUpload
                    conversationId={chat.conversationId}
                    disabled={busy}
                    onAsk={(question, id) => void chat.sendMessage(question, false, id)}
                  />
                )}

                <button
                  type="button"
                  aria-label={speech.listening ? 'Stop voice input' : 'Start voice input'}
                  aria-pressed={speech.listening}
                  disabled={busy || speech.transcribing || !speech.supported}
                  title={
                    speech.supported
                      ? 'Voice input — transcribed on our server, recording deleted'
                      : 'Voice input unavailable in this browser'
                  }
                  onClick={() => {
                    if (speech.listening) {
                      speech.stop()
                    } else {
                      speech.start()
                    }
                  }}
                  className={`relative shrink-0 rounded-xl border p-3 transition disabled:opacity-40 ${
                    speech.listening
                      ? 'border-ember-400/50 bg-ember-500/15 text-ember-300'
                      : 'border-white/[0.07] bg-white/[0.04] text-tide-300 hover:border-tide-300/40 hover:bg-tide-400/10'
                  }`}
                >
                  {speech.listening && (
                    <span className="absolute inset-0 animate-pulse-ring rounded-xl border border-ember-400/60" />
                  )}
                  {speech.listening ? <MicOff size={19} /> : <Mic size={19} />}
                </button>

                <AnimatePresence mode="popLayout" initial={false}>
                  {chat.loading ? (
                    <motion.button
                      key="stop"
                      type="button"
                      aria-label="Stop response"
                      onClick={chat.stopResponse}
                      initial={{ scale: 0.6, opacity: 0 }}
                      animate={{ scale: 1, opacity: 1 }}
                      exit={{ scale: 0.6, opacity: 0 }}
                      className="relative shrink-0 rounded-xl border border-white/15 bg-abyss-600 p-3 text-ink-50 hover:bg-abyss-500"
                    >
                      <Square size={19} />
                    </motion.button>
                  ) : (
                    <motion.button
                      key="send"
                      type="submit"
                      aria-label="Send message"
                      disabled={!input.trim() || busy}
                      initial={{ scale: 0.6, opacity: 0 }}
                      animate={{ scale: 1, opacity: 1 }}
                      exit={{ scale: 0.6, opacity: 0 }}
                      className="btn-primary shrink-0 !rounded-xl p-3"
                    >
                      <Send size={19} />
                    </motion.button>
                  )}
                </AnimatePresence>
              </form>

              <p className="mt-2 text-center text-[0.7rem] text-ink-500">
                Synthetic demo only. Not a substitute for medical advice.
                {speech.supported
                  ? ' Voice is transcribed on our server and the recording is deleted.'
                  : ' Voice input is unavailable in this browser.'}
              </p>
            </div>
          </div>
        </section>

        <AnimatePresence>
          {showSecurity && (
            <motion.div
              key="security"
              initial={{ opacity: 0, x: 40 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: 40 }}
              transition={{ duration: 0.45, ease }}
              className="theme-dev bg-abyss-900 max-h-[30dvh] min-h-0 shrink-0 overflow-y-auto lg:max-h-none lg:w-80 xl:w-[22rem]"
            >
              <SecurityPanel
                key={chat.latestResponse?.message_id ?? 'pending'}
                response={chat.latestResponse}
              />
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      <SourcePanel
        sources={
          chat.messages.find((message) => message.id === citation?.messageId)?.response?.sources ??
          []
        }
        activeLabel={citation?.label ?? null}
        onSelect={(label) => setCitation((current) => (current ? { ...current, label } : null))}
        onClose={closeCitation}
      />
    </main>
  )
}
