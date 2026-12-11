import { ApiError } from './api'
import { getCsrfToken } from './auth'

/** What the server returns for a recording. The audio itself is not kept. */
export interface TranscribeResponse {
  transcript: string
  duration_seconds: number
  transcribe_ms: number
  note: string
}

/** Same as the server's limit; recording stops on its own at this length. */
export const MAX_RECORDING_SECONDS = 60

/**
 * Send a recording to our server, where faster-whisper turns it into text.
 * Nothing is answered here: the user confirms the text and sends it through
 * the normal chat, so it meets every security check typed text meets.
 */
export async function transcribeAudio(audio: Blob): Promise<TranscribeResponse> {
  const extension = audio.type.includes('mp4') ? 'm4a' : audio.type.includes('ogg') ? 'ogg' : 'webm'
  const form = new FormData()
  form.append('file', audio, `question.${extension}`)

  const response = await fetch('/api/voice/transcribe', {
    method: 'POST',
    credentials: 'include',
    headers: { Accept: 'application/json', 'X-CSRF-Token': getCsrfToken() },
    body: form,
  })

  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new ApiError(
      response.status,
      typeof data?.detail === 'string'
        ? data.detail
        : 'Voice input failed. You can continue typing.',
    )
  }
  return (await response.json()) as TranscribeResponse
}
