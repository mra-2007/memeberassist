import { useRef, useState } from 'react'
import { LoaderCircle, Paperclip } from 'lucide-react'
import { MAX_STATEMENT_BYTES, STATEMENT_ACCEPT, uploadStatement } from '../lib/uploads'
import type { StatementUploadResponse } from '../types/chat'

interface StatementUploadProps {
  conversationId: number | null
  disabled: boolean
  onUploaded: (result: StatementUploadResponse) => void
  onError: (message: string) => void
}

/**
 * Paperclip button for explain-my-claim: upload a claim statement or EOB
 * (PDF, PNG or JPG). The file is read and deleted on the server; the chat then
 * asks about it.
 */
export default function StatementUpload({
  conversationId,
  disabled,
  onUploaded,
  onError,
}: StatementUploadProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [uploading, setUploading] = useState(false)

  async function handleFile(file: File | undefined) {
    if (!file) return
    if (file.size > MAX_STATEMENT_BYTES) {
      onError('Files are limited to 5 MB.')
      return
    }
    setUploading(true)
    try {
      onUploaded(await uploadStatement(file, conversationId))
    } catch (err) {
      onError(err instanceof Error ? err.message : 'Unable to upload the statement.')
    } finally {
      setUploading(false)
      if (inputRef.current) inputRef.current.value = ''
    }
  }

  return (
    <>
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
        className="shrink-0 rounded-xl bg-slate-100 p-3 text-teal-700 transition hover:bg-teal-100 disabled:opacity-40"
      >
        {uploading ? <LoaderCircle size={20} className="animate-spin" /> : <Paperclip size={20} />}
      </button>
    </>
  )
}
