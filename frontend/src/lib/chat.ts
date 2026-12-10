import { ApiError } from './api'
import { apiPost, getCsrfToken } from './auth'
import type {
  ChatRequest,
  ChatEvent,
  DoneEvent,
  FeedbackRequest,
  FeedbackResponse,
  HandoffResponse,
} from '../types/chat'

export async function streamChat(
  request: ChatRequest,
  onEvent: (event: ChatEvent) => void,
  signal?: AbortSignal,
): Promise<DoneEvent> {
  const response = await fetch('/api/chat', {
    method: 'POST',
    credentials: 'include',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'X-CSRF-Token': getCsrfToken(),
    },
    body: JSON.stringify(request),
    ...(signal ? { signal } : {}),
  })

  if (!response.ok) {
    const data = await response.json().catch(() => null)

    throw new ApiError(
      response.status,
      typeof data?.detail === 'string'
        ? data.detail
        : 'Unable to send your message. Please try again.',
    )
  }

  if (!response.body) {
    throw new Error('The server returned an empty response.')
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()

  let buffer = ''

  function parseEvent(block: string): ChatEvent | null {
    const data = block
      .split(/\r?\n/)
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart())
      .join('\n')

    if (!data) return null

    return JSON.parse(data) as ChatEvent
  }

  function handleEvent(event: ChatEvent): void {
    if (event.type === 'error') {
      throw new Error(event.detail)
    }

    onEvent(event)
  }

  try {
    while (true) {
      const { done, value } = await reader.read()

      if (done) {
        buffer += decoder.decode()
      } else {
        buffer += decoder.decode(value, { stream: true })
      }

      const blocks = buffer.split(/\r?\n\r?\n/)
      buffer = blocks.pop() ?? ''

      if (done && buffer.trim()) {
        blocks.push(buffer)
        buffer = ''
      }

      for (const block of blocks) {
        const event = parseEvent(block)

        if (!event) continue

        handleEvent(event)

        if (event.type === 'done') {
          return event
        }
      }

      if (done) break
    }

    throw new Error(
      'The response was interrupted. Please try again.',
    )
  } finally {
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}

export async function submitFeedback(
  request: FeedbackRequest,
): Promise<FeedbackResponse> {
  return apiPost<FeedbackResponse>(
    '/api/feedback',
    request,
  )
}

export async function requestHandoff(
  conversationId: number,
): Promise<HandoffResponse> {
  return apiPost<HandoffResponse>(
    '/api/handoff',
    { conversation_id: conversationId },
  )
}
