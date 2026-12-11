import { ApiError } from './api'
import { getCsrfToken } from './auth'
/** What the server reports about an upload. It never includes document text. */
export interface StatementUploadResponse {
  upload_id: number
  conversation_id: number
  read_by: string
  pages: number
  codes_found: string[]
  removed_instruction_lines: number
  suggested_question: string
  note: string
}

/** Same limit as the server; checked here only to fail fast. */
export const MAX_STATEMENT_BYTES = 5 * 1024 * 1024
export const STATEMENT_ACCEPT = '.pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg'

/**
 * Upload a claim statement. The server reads it, masks the text, deletes the
 * file and returns what it found — never the document text itself.
 */
export async function uploadStatement(
  file: File,
  conversationId: number | null,
): Promise<StatementUploadResponse> {
  const form = new FormData()
  form.append('file', file)
  if (conversationId !== null) {
    form.append('conversation_id', String(conversationId))
  }

  const response = await fetch('/api/uploads/statement', {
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
        : 'Unable to upload the statement. Please try again.',
    )
  }
  return (await response.json()) as StatementUploadResponse
}
