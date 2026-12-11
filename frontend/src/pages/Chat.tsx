import RefillCards from '../components/RefillCards'
import ProviderCards from '../components/ProviderCards'
import SourceCitation from '../components/SourceCitation'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import {
  HeartPulse,
  Plus,
  Send,
  Square,
  Bot,
  UserRound,
  ThumbsUp,
  ThumbsDown,
  Headphones,
  FileText,
  ShieldCheck,
  LogOut,
  Sparkles,
  AlertCircle,
  LoaderCircle,
  Mic,
  MicOff,
} from 'lucide-react'
import { useChat } from '../hooks/useChat'
import { useVoiceInput } from '../hooks/useVoiceInput'
import StatementUpload from '../components/StatementUpload'
import SuggestionChips from '../components/SuggestionChips'
import DownloadLinks from '../components/DownloadLinks'
import SecurityPanel from '../components/SecurityPanel'
import type { User } from '../types/auth'

interface ChatProps {
  user: User
  signOut: () => Promise<void>
  error: string | null
}

const suggestions = [
  'Is an MRI covered under my plan?',
  'What is my remaining deductible?',
  'Can you explain my claim status?',
  'What are my prescription benefits?',
]

export default function Chat({ user, signOut, error: authError }: ChatProps) {
  const chat = useChat()
  const [input, setInput] = useState('')
  const [showSecurity, setShowSecurity] = useState(false)
  const bottomRef = useRef<HTMLDivElement>(null)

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

  return (
    <main className="flex h-dvh flex-col overflow-hidden bg-slate-50">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-4 lg:px-8">
        <div className="flex items-center gap-3">
          <div className="rounded-xl bg-teal-700 p-2.5 text-white">
            <HeartPulse size={24} />
          </div>
          <div>
            <h1 className="text-lg font-bold text-slate-900">MemberAssist</h1>
            <p className="text-xs text-slate-500">
              {user.role === 'provider' ? 'Provider workspace' : 'Healthcare assistance'}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            aria-expanded={showSecurity}
            onClick={() => setShowSecurity(!showSecurity)}
            className="flex items-center gap-2 rounded-lg border border-teal-200 px-3 py-2 text-xs font-semibold text-teal-800 hover:bg-teal-50"
          >
            <ShieldCheck size={17} />
            Security
          </button>

          <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-800">
            Synthetic Data Demo
          </span>

          <button
            type="button"
            onClick={() => {
              speech.cancel()
              void signOut().catch(() => undefined)
            }}
            className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm hover:bg-slate-100"
          >
            <LogOut size={16} />
            Sign out
          </button>
        </div>
      </header>

      {user.role === 'member' && (user.refill_alert_count ?? 0) > 0 && (
        <section
          aria-label="Medication refill reminder"
          className="flex flex-wrap items-center justify-between gap-3 border-b border-amber-200 bg-amber-50 px-4 py-3"
        >
          <div className="flex items-center gap-2 text-sm text-amber-900">
            <AlertCircle size={18} />
            <span>
              Medication refill reminder: {user.refill_alert_count} overdue or due within 7 days.
            </span>
          </div>

          <button
            type="button"
            disabled={busy}
            onClick={() => send('When are my medication refills due?')}
            className="rounded-lg border border-amber-300 px-3 py-2 text-xs font-semibold text-amber-900 disabled:opacity-50"
          >
            View refill schedule
          </button>
        </section>
      )}

      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
        <aside className="flex shrink-0 flex-wrap gap-2 border-b border-slate-200 bg-white p-2 lg:w-56 lg:flex-col lg:flex-nowrap lg:border-b-0 lg:border-r lg:p-4 xl:w-64">
          <button
            type="button"
            disabled={chat.actionPending}
            onClick={() => {
              speech.cancel()
              chat.newChat()
              setInput('')
            }}
            className="flex items-center justify-center gap-2 rounded-xl bg-teal-700 px-4 py-3 text-sm font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
          >
            <Plus size={18} />
            New conversation
          </button>

          <div className="hidden rounded-xl bg-slate-50 p-4 lg:block">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-800">
              <UserRound size={18} />
              Your profile
            </div>

            <p className="mt-3 text-sm font-medium text-slate-800">{user.display_name}</p>

            <p className="mt-1 text-xs capitalize text-slate-500">{user.role}</p>

            {user.member_id && (
              <p className="mt-2 text-xs text-slate-500">Member ID: {user.member_id}</p>
            )}

            {user.plan_name && (
              <p className="mt-2 text-sm font-medium text-teal-700">{user.plan_name}</p>
            )}
          </div>

          <div className="hidden rounded-xl border border-teal-100 bg-teal-50 p-4 lg:block">
            <div className="flex items-center gap-2 text-sm font-semibold text-teal-800">
              <ShieldCheck size={18} />
              Privacy first
            </div>
            <p className="mt-2 text-xs leading-relaxed text-teal-700">
              This educational prototype uses synthetic healthcare information only.
            </p>
          </div>

          <button
            type="button"
            disabled={busy || chat.handoffId !== null}
            onClick={() => void chat.talkToPerson()}
            className="flex items-center justify-center gap-2 rounded-xl border border-teal-200 px-4 py-3 text-sm font-semibold text-teal-800 hover:bg-teal-50 disabled:opacity-50 lg:mt-auto"
          >
            <Headphones size={18} />
            {chat.handoffId !== null ? 'Assistance requested' : 'Talk to a person'}
          </button>
        </aside>

        <section className="flex min-h-0 min-w-0 flex-1 flex-col">
          <div className="flex-1 overflow-y-auto px-4 py-6 lg:px-10">
            <div className="mx-auto max-w-3xl">
              {chat.messages.length === 0 && (
                <div className="py-8 text-center lg:py-16">
                  <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-teal-100 text-teal-700">
                    <Sparkles size={32} />
                  </div>

                  <h2 className="mt-6 text-3xl font-bold text-slate-900">
                    {user.role === 'provider'
                      ? 'How can we support your practice?'
                      : 'How can I help you today?'}
                  </h2>

                  <p className="mt-3 text-sm leading-relaxed text-slate-500">
                    {user.role === 'provider'
                      ? 'Explore coverage policies, authorization requirements, procedure codes and claims guidance.'
                      : 'Ask about your healthcare coverage, benefits, claims or plan documents.'}
                  </p>

                  <div className="mt-8 grid gap-3 sm:grid-cols-2">
                    {(user.role === 'provider'
                      ? [
                          'What are the prior authorization requirements for an MRI?',
                          'How do I understand a claim denial reason?',
                          'Explain CPT and ICD-10 codes.',
                          'Where can I find coverage policy documents?',
                        ]
                      : suggestions
                    ).map((suggestion) => (
                      <button
                        key={suggestion}
                        type="button"
                        disabled={busy}
                        onClick={() => send(suggestion)}
                        className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 text-left text-sm text-slate-700 transition hover:border-teal-400 hover:bg-teal-50 disabled:opacity-50"
                      >
                        <FileText size={20} className="shrink-0 text-teal-700" />
                        {suggestion}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              <div className="space-y-6">
                {chat.messages.map((message) => (
                  <article
                    key={message.id}
                    className={`flex gap-3 ${message.role === 'user' ? 'flex-row-reverse' : ''}`}
                  >
                    <div
                      className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${
                        message.role === 'user'
                          ? 'bg-slate-200 text-slate-700'
                          : 'bg-teal-700 text-white'
                      }`}
                    >
                      {message.role === 'user' ? <UserRound size={19} /> : <Bot size={20} />}
                    </div>

                    <div className="min-w-0 max-w-[85%]">
                      <p
                        className={`mb-1 text-xs font-semibold text-slate-500 ${
                          message.role === 'user' ? 'text-right' : ''
                        }`}
                      >
                        {message.role === 'user' ? 'You' : 'MemberAssist'}
                      </p>

                      <div
                        className={`whitespace-pre-wrap break-words rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                          message.role === 'user'
                            ? 'bg-teal-700 text-white'
                            : 'border border-slate-200 bg-white text-slate-800'
                        }`}
                      >
                        {message.text || (
                          <div role="status" className="flex items-center gap-2 text-slate-500">
                            <LoaderCircle size={18} className="animate-spin" />
                            {chat.stage || 'Preparing your answer…'}
                          </div>
                        )}
                      </div>

                      {message.response?.path === 'answered' && message.response.refills && (
                        <RefillCards refills={message.response.refills} />
                      )}
                      {message.response?.path === 'answered' && message.response.providers && (
                        <ProviderCards providers={message.response.providers} />
                      )}

                      {message.response && message.response.sources.length > 0 && (
                        <div className="mt-3">
                          <p className="mb-2 text-xs font-semibold text-slate-500">SOURCES</p>

                          <div className="flex flex-wrap gap-2">
                            {message.response.sources.map((source, index) => (
                              <SourceCitation key={`${source.label}-${index}`} source={source} />
                            ))}
                          </div>
                        </div>
                      )}

                      {message.response?.message_id != null && (
                        <div className="mt-3 flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            aria-label="Helpful answer"
                            aria-pressed={message.rating === 1}
                            disabled={busy}
                            onClick={() => void chat.rateMessage(message.id, 1)}
                            className={`rounded-lg p-2 hover:bg-teal-50 ${
                              message.rating === 1 ? 'bg-teal-100 text-teal-700' : 'text-slate-500'
                            }`}
                          >
                            <ThumbsUp size={17} />
                          </button>

                          <button
                            type="button"
                            aria-label="Unhelpful answer"
                            aria-pressed={message.rating === -1}
                            disabled={busy}
                            onClick={() => void chat.rateMessage(message.id, -1)}
                            className={`rounded-lg p-2 hover:bg-red-50 ${
                              message.rating === -1 ? 'bg-red-100 text-red-700' : 'text-slate-500'
                            }`}
                          >
                            <ThumbsDown size={17} />
                          </button>

                          {message.response.can_expand &&
                            message.response === chat.latestResponse && (
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => void chat.tellMeMore()}
                                className="rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium text-teal-700 hover:bg-teal-50"
                              >
                                Tell me more
                              </button>
                            )}
                        </div>
                      )}

                      {message.response?.offer_human && chat.handoffId === null && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void chat.talkToPerson()}
                          className="mt-3 flex items-center gap-2 rounded-lg border border-teal-200 px-3 py-2 text-xs font-semibold text-teal-700"
                        >
                          <Headphones size={16} />
                          Talk to a person
                        </button>
                      )}

                      <DownloadLinks response={message.response} />

                      {message.response && message.response === chat.latestResponse && (
                        <SuggestionChips
                          response={message.response}
                          disabled={busy}
                          onPick={send}
                        />
                      )}
                    </div>
                  </article>
                ))}
              </div>

              {chat.handoffId !== null && (
                <div
                  role="status"
                  className="mt-5 rounded-xl border border-teal-200 bg-teal-50 p-4 text-sm text-teal-800"
                >
                  {chat.handoffNotice || 'Your conversation has been referred to a human agent.'}
                  <p className="mt-1 text-xs">Reference: #{chat.handoffId}</p>
                </div>
              )}

              <div ref={bottomRef} />
            </div>
          </div>

          <div className="border-t border-slate-200 bg-white p-4">
            <div className="mx-auto max-w-3xl">
              {(chat.error || authError) && (
                <div
                  role="alert"
                  className="mb-3 flex items-start gap-2 rounded-xl bg-red-50 p-3 text-sm text-red-700"
                >
                  <AlertCircle size={18} className="shrink-0" />
                  {chat.error || authError}
                </div>
              )}

              {speech.error && (
                <div
                  role="alert"
                  className="mb-3 rounded-lg bg-amber-50 p-3 text-xs text-amber-800"
                >
                  {speech.error}
                </div>
              )}

              {speech.listening && (
                <div
                  role="status"
                  className="mb-3 flex items-center gap-2 rounded-lg bg-teal-50 p-3 text-xs font-medium text-teal-800"
                >
                  <span className="h-2 w-2 animate-pulse rounded-full bg-red-500" />
                  Listening… Speak your synthetic demo question, then press the mic again.
                </div>
              )}

              {speech.transcribing && (
                <div
                  role="status"
                  className="mb-3 flex items-center gap-2 rounded-lg bg-teal-50 p-3 text-xs font-medium text-teal-800"
                >
                  <LoaderCircle size={14} className="animate-spin" />
                  Transcribing on our server… Check the text before you send it.
                </div>
              )}

              <form
                onSubmit={handleSubmit}
                className="flex items-end gap-3 rounded-2xl border border-slate-300 bg-white p-3 focus-within:border-teal-600"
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
                  className="min-w-0 flex-1 resize-none bg-transparent p-2 text-sm outline-none"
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
                  className={`shrink-0 rounded-xl p-3 transition disabled:opacity-40 ${
                    speech.listening
                      ? 'animate-pulse bg-red-100 text-red-700'
                      : 'bg-slate-100 text-teal-700 hover:bg-teal-100'
                  }`}
                >
                  {speech.listening ? <MicOff size={20} /> : <Mic size={20} />}
                </button>

                {chat.loading ? (
                  <button
                    type="button"
                    aria-label="Stop response"
                    onClick={chat.stopResponse}
                    className="rounded-xl bg-slate-800 p-3 text-white"
                  >
                    <Square size={20} />
                  </button>
                ) : (
                  <button
                    type="submit"
                    aria-label="Send message"
                    disabled={!input.trim() || busy}
                    className="rounded-xl bg-teal-700 p-3 text-white hover:bg-teal-800 disabled:opacity-40"
                  >
                    <Send size={20} />
                  </button>
                )}
              </form>

              <p className="mt-2 text-center text-xs text-slate-500">
                Synthetic demo only. Not a substitute for medical advice.
                {speech.supported
                  ? ' Voice recognition may use external browser services.'
                  : ' Voice input is unavailable in this browser.'}
              </p>
            </div>
          </div>
        </section>

        {showSecurity && (
          <div className="max-h-[30dvh] min-h-0 shrink-0 overflow-y-auto lg:max-h-none lg:w-72 xl:w-80">
            <SecurityPanel
              key={chat.latestResponse?.message_id ?? 'pending'}
              response={chat.latestResponse}
            />
          </div>
        )}
      </div>
    </main>
  )
}
