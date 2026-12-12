import { useRef, useState } from 'react'
import { AlertCircle, LoaderCircle, Paperclip, X } from 'lucide-react'
import { MAX_STATEMENT_BYTES, STATEMENT_ACCEPT, uploadStatement } from '../lib/uploads'
import type { StatementUploadResponse } from '../lib/uploads'

interface StatementUploadProps {
  /** The open chat, or null for a new one (the server then creates it). */
  conversationId: number | null
  disabled: boolean
  /** Ask about the statement in the chat the upload belongs to. */
  onAsk: (question: string, conversationId: number) => void
}

function describe(result: StatementUploadResponse): string {
  const removed = result.removed_instruction_lines
  const how = result.read_by.replace(' on our server', '')
  return (
    `Statement read on our server (${how}) and deleted.` +
    (removed > 0
      ? ` ${removed} line${removed === 1 ? '' : 's'} that looked like instructions to an AI ${
          removed === 1 ? 'was' : 'were'
        } removed.`
      : '')
  )
}

/**
 * Explain-my-claim: a paperclip button that uploads a claim statement or EOB
 * (PDF, PNG or JPG). The file is read and deleted on the server, then the chat
 * asks about it. Self-contained so the chat page needs only one element.
 */
export default function StatementUpload({ conversationId, disabled, onAsk }: StatementUploadProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [uploading, setUploading] = useState(false)
  const [notice, setNotice] = useState<{ text: string; error: boolean } | null>(null)

  // After "New conversation" the last upload's note no longer applies; while the
  // first answer is on its way the chat has no id yet, so keep it while busy.
  const shown = notice && (notice.error || disabled || conversationId !== null) ? notice : null

  async function handleFile(file: File | undefined) {
    if (!file) return
    if (file.size > MAX_STATEMENT_BYTES) {
      setNotice({ text: 'Files are limited to 5 MB.', error: true })
      return
    }
    setUploading(true)
    setNotice(null)
    try {
      const result = await uploadStatement(file, conversationId)
      setNotice({ text: describe(result), error: false })
      onAsk(result.suggested_question, result.conversation_id)
    } catch (err) {
      setNotice({
        text: err instanceof Error ? err.message : 'Unable to upload the statement.',
        error: true,
      })
    } finally {
      setUploading(false)
      if (inputRef.current) inputRef.current.value = ''
    }
  }

  return (
    <div className="relative shrink-0">
      {shown && (
        <div
          role={shown.error ? 'alert' : 'status'}
          className={`absolute bottom-full right-0 z-10 mb-3 flex w-72 items-start gap-2 rounded-xl border p-3 text-xs shadow-[0_20px_50px_-20px_rgba(0,0,0,0.9)] backdrop-blur-xl ${
            shown.error
              ? 'border-ember-400/30 bg-abyss-900/95 text-ember-300'
              : 'border-kelp-400/30 bg-abyss-900/95 text-kelp-300'
          }`}
        >
          {shown.error && <AlertCircle size={16} className="shrink-0" />}
          <span className="flex-1">{shown.text}</span>
          <button
            type="button"
            aria-label="Dismiss"
            onClick={() => setNotice(null)}
            className="shrink-0 opacity-70 hover:opacity-100"
          >
            <X size={14} />
          </button>
        </div>
      )}
      <input
        ref={inputRef}
        type="file"
        accept={STATEMENT_ACCEPT}
        className="hidden"
        aria-hidden="true"
        tabIndex={-1}
        onChange={(event) => void handleFile(event.target.files?.[0])}
      />
      <button
        type="button"
        aria-label="Upload a claim statement"
        title="Upload a claim statement or EOB (PDF, PNG or JPG, up to 5 MB)"
        disabled={disabled || uploading}
        onClick={() => inputRef.current?.click()}
        className="rounded-xl border border-white/[0.07] bg-white/[0.04] p-3 text-tide-300 transition hover:border-tide-300/40 hover:bg-tide-400/10 disabled:opacity-40"
      >
        {uploading ? <LoaderCircle size={19} className="animate-spin" /> : <Paperclip size={19} />}
      </button>
    </div>
  )
}
