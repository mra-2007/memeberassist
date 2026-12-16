import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { getAgentReplies } from '../lib/agent'
import type { AgentReplyItem } from '../types/agent'

interface AgentRepliesProps {
  conversationId: number | null
}

const POLL_MS = 8000

/** Replies a care-team agent sent after a handoff, polled while the chat is open. */
export default function AgentReplies({ conversationId }: AgentRepliesProps) {
  const [replies, setReplies] = useState<AgentReplyItem[]>([])

  useEffect(() => {
    if (conversationId === null) return

    const controller = new AbortController()

    async function poll() {
      try {
        const result = await getAgentReplies(conversationId as number, controller.signal)
        setReplies(result)
      } catch {
        // A failed poll is retried on the next tick; the notice above still shows.
      }
    }

    void poll()
    const timer = window.setInterval(() => void poll(), POLL_MS)

    return () => {
      controller.abort()
      window.clearInterval(timer)
    }
  }, [conversationId])

  if (replies.length === 0) return null

  return (
    <div className="mt-3 space-y-2">
      <AnimatePresence initial={false}>
        {replies.map((reply) => (
          <motion.div
            key={reply.id}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            className="rounded-xl border border-kelp-400/25 bg-white/60 px-3.5 py-2.5 text-sm leading-relaxed text-ink-50"
          >
            <p className="mb-1 text-[0.68rem] font-semibold uppercase tracking-wide text-kelp-300">
              Care team agent · {new Date(reply.at).toLocaleTimeString()}
            </p>
            <p className="whitespace-pre-wrap break-words">{reply.text}</p>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  )
}
