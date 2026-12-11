import { useEffect, useRef, useState } from 'react'
import { MAX_RECORDING_SECONDS, transcribeAudio } from '../lib/voice'

const MIME_TYPES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']

function pickMimeType(): string | undefined {
  return MIME_TYPES.find((type) => MediaRecorder.isTypeSupported(type))
}

/**
 * Voice input (Phase 14): record in the browser, transcribe on our server with
 * faster-whisper, and hand the text back for the user to check before sending.
 * The browser's own cloud speech service is not used.
 */
export function useVoiceInput(onTranscript: (text: string) => void) {
  const [listening, setListening] = useState(false)
  const [transcribing, setTranscribing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const recorderRef = useRef<MediaRecorder | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const timerRef = useRef<number | null>(null)
  // Bumped on cancel so a late recording or transcript is ignored.
  const sessionRef = useRef(0)
  const onTranscriptRef = useRef(onTranscript)

  useEffect(() => {
    onTranscriptRef.current = onTranscript
  }, [onTranscript])

  const supported =
    typeof window !== 'undefined' &&
    typeof window.MediaRecorder === 'function' &&
    !!navigator.mediaDevices?.getUserMedia

  function release() {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current)
      timerRef.current = null
    }
    streamRef.current?.getTracks().forEach((track) => track.stop())
    streamRef.current = null
    recorderRef.current = null
  }

  useEffect(() => {
    return () => {
      sessionRef.current += 1
      const recorder = recorderRef.current
      if (recorder && recorder.state !== 'inactive') recorder.stop()
      release()
    }
  }, [])

  function cancel() {
    sessionRef.current += 1
    const recorder = recorderRef.current
    if (recorder && recorder.state !== 'inactive') recorder.stop()
    release()
    setListening(false)
    setTranscribing(false)
  }

  function stop() {
    const recorder = recorderRef.current
    if (recorder && recorder.state !== 'inactive') recorder.stop()
  }

  async function start() {
    if (recorderRef.current || transcribing) return
    setError(null)

    if (!supported) {
      setError('Voice input is not supported by this browser.')
      return
    }

    const session = ++sessionRef.current
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch (err) {
      const name = err instanceof DOMException ? err.name : ''
      setError(
        name === 'NotAllowedError'
          ? 'Microphone permission was denied.'
          : name === 'NotFoundError'
            ? 'No available microphone was detected.'
            : 'Unable to start voice input.',
      )
      return
    }
    if (session !== sessionRef.current) {
      stream.getTracks().forEach((track) => track.stop())
      return
    }

    const mimeType = pickMimeType()
    const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
    const chunks: Blob[] = []

    recorder.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data)
    }

    recorder.onstop = () => {
      release()
      setListening(false)
      if (session !== sessionRef.current) return

      const audio = new Blob(chunks, { type: recorder.mimeType || mimeType || 'audio/webm' })
      chunks.length = 0
      if (audio.size === 0) {
        setError('No speech was recorded. Please try again.')
        return
      }

      setTranscribing(true)
      transcribeAudio(audio)
        .then((result) => {
          if (session === sessionRef.current) onTranscriptRef.current(result.transcript)
        })
        .catch((err: unknown) => {
          if (session !== sessionRef.current) return
          setError(
            err instanceof Error ? err.message : 'Voice input failed. You can continue typing.',
          )
        })
        .finally(() => {
          if (session === sessionRef.current) setTranscribing(false)
        })
    }

    streamRef.current = stream
    recorderRef.current = recorder
    recorder.start()
    setListening(true)
    timerRef.current = window.setTimeout(stop, MAX_RECORDING_SECONDS * 1000)
  }

  return {
    supported,
    listening,
    transcribing,
    error,
    start: () => void start(),
    stop,
    cancel,
  }
}
