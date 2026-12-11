import { useEffect, useRef, useState } from 'react'
import { streamChat, submitFeedback, requestHandoff } from '../lib/chat'
import type { ChatMessage, DoneEvent } from '../types/chat'

export function useChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [conversationId, setConversationId] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)
  const [stage, setStage] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [latestResponse, setLatestResponse] = useState<DoneEvent | null>(null)
  const [handoffId, setHandoffId] = useState<number | null>(null)
  const [handoffNotice, setHandoffNotice] = useState('')
  const [actionPending, setActionPending] = useState(false)

  const controllerRef = useRef<AbortController | null>(null)
  const actionRef = useRef(false)

  useEffect(() => {
    return () => {
      controllerRef.current?.abort()
      controllerRef.current = null
    }
  }, [])

  /**
   * Send a message. `conversationOverride` is for a chat that the server has
   * just created, such as by a statement upload, before React state catches up.
   */
  async function sendMessage(
    text: string,
    detailed = false,
    conversationOverride?: number,
  ): Promise<void> {
    const message = text.trim()

    if (!message || controllerRef.current || actionRef.current) return

    const controller = new AbortController()
    controllerRef.current = controller

    const userId = crypto.randomUUID()
    const assistantId = crypto.randomUUID()

    setLoading(true)
    setError(null)
    setStage('Processing your question…')
    setLatestResponse(null)

    setMessages((previous) => [
      ...previous,
      { id: userId, role: 'user', text: message },
      { id: assistantId, role: 'assistant', text: '' },
    ])

    try {
      const result = await streamChat(
        {
          message,
          conversation_id: conversationOverride ?? conversationId,
          detailed,
        },
        (event) => {
          if (controllerRef.current !== controller) return

          if (event.type === 'stage') {
            setStage(event.label)
          }

          if (event.type === 'delta') {
            setStage('')

            setMessages((previous) =>
              previous.map((item) =>
                item.id === assistantId ? { ...item, text: item.text + event.text } : item,
              ),
            )
          }
        },
        controller.signal,
      )

      if (controllerRef.current !== controller) return

      setConversationId(result.conversation_id)
      setLatestResponse(result)

      if (result.handoff_id !== null) {
        setHandoffId(result.handoff_id)
      }

      setMessages((previous) =>
        previous.map((item) =>
          item.id === assistantId
            ? {
                ...item,
                text: result.reply,
                response: result,
              }
            : item,
        ),
      )
    } catch (err) {
      if (controllerRef.current !== controller) return

      const cancelled = controller.signal.aborted

      setMessages((previous) =>
        previous.map((item) =>
          item.id === assistantId
            ? {
                ...item,
                text: cancelled ? 'Response stopped.' : 'Unable to complete the response.',
                failed: true,
              }
            : item,
        ),
      )

      if (!cancelled) {
        setError(
          err instanceof Error ? err.message : 'Unable to send your message. Please try again.',
        )
      }
    } finally {
      if (controllerRef.current === controller) {
        controllerRef.current = null
        setLoading(false)
        setStage('')
      }
    }
  }

  function stopResponse(): void {
    controllerRef.current?.abort()
  }

  function newChat(): void {
    if (actionRef.current) return

    controllerRef.current?.abort()
    controllerRef.current = null

    setMessages([])
    setConversationId(null)
    setLatestResponse(null)
    setLoading(false)
    setStage('')
    setError(null)
    setHandoffId(null)
    setHandoffNotice('')
  }

  async function tellMeMore(): Promise<void> {
    if (!latestResponse?.can_expand) return
    await sendMessage('Tell me more', true)
  }

  async function rateMessage(id: string, rating: 1 | -1): Promise<void> {
    const message = messages.find((item) => item.id === id)
    const messageId = message?.response?.message_id

    if (messageId == null || actionRef.current || controllerRef.current) return

    actionRef.current = true
    setActionPending(true)
    setError(null)

    try {
      const result = await submitFeedback({
        message_id: messageId,
        rating,
      })

      setMessages((previous) =>
        previous.map((item) => (item.id === id ? { ...item, rating } : item)),
      )

      if (result.handoff_id !== null) {
        setHandoffId(result.handoff_id)
        setHandoffNotice('Your conversation has been referred to a human agent.')
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to submit feedback. Please try again.')
    } finally {
      actionRef.current = false
      setActionPending(false)
    }
  }

  async function talkToPerson(): Promise<void> {
    if (actionRef.current || controllerRef.current || handoffId !== null) return

    if (conversationId === null) {
      setError('Please start a conversation before requesting human assistance.')
      return
    }

    actionRef.current = true
    setActionPending(true)
    setError(null)

    try {
      const result = await requestHandoff(conversationId)

      setHandoffId(result.handoff_id)
      setHandoffNotice(result.message)
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Unable to request assistance. Please try again.',
      )
    } finally {
      actionRef.current = false
      setActionPending(false)
    }
  }

  return {
    messages,
    conversationId,
    loading,
    stage,
    error,
    latestResponse,
    handoffId,
    handoffNotice,
    actionPending,
    sendMessage,
    stopResponse,
    newChat,
    tellMeMore,
    rateMessage,
    talkToPerson,
  }
}
