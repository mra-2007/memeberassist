import { useEffect, useRef, useState } from 'react'

export function useSpeechRecognition(
  onTranscript: (text: string) => void,
) {
  const [listening, setListening] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const recognitionRef = useRef<SpeechRecognition | null>(null)

  const Recognition =
    window.SpeechRecognition ||
    window.webkitSpeechRecognition

  const supported = typeof Recognition === 'function'

  useEffect(() => {
    return () => {
      const recognition = recognitionRef.current
      recognitionRef.current = null

      if (recognition) {
        recognition.onresult = null
        recognition.onend = null
        recognition.onerror = null
        recognition.abort()
      }
    }
  }, [])

  function cancel() {
    const recognition = recognitionRef.current
    recognitionRef.current = null

    if (recognition) {
      recognition.onresult = null
      recognition.onend = null
      recognition.onerror = null
      recognition.abort()
    }

    setListening(false)
  }

  function stop() {
    recognitionRef.current?.stop()
  }

  function start() {
    if (recognitionRef.current) return

    setError(null)

    if (!supported) {
      setError('Voice input is not supported by this browser.')
      return
    }

    const recognition = new Recognition()

    recognition.lang = 'en-US'
    recognition.continuous = false
    recognition.interimResults = false
    recognition.maxAlternatives = 1

    recognition.onresult = (event) => {
      if (recognitionRef.current !== recognition) return

      const transcript = Array.from(event.results)
        .filter((result) => result.isFinal)
        .map((result) => result[0]?.transcript ?? '')
        .join(' ')
        .trim()

      if (transcript) {
        onTranscript(transcript)
      }
    }

    recognition.onerror = (event) => {
      if (recognitionRef.current !== recognition) return

      switch (event.error) {
        case 'not-allowed':
        case 'service-not-allowed':
          setError('Microphone or speech recognition permission was denied.')
          break

        case 'no-speech':
          setError('No speech detected. Please try again.')
          break

        case 'audio-capture':
          setError('No available microphone was detected.')
          break

        case 'network':
          setError('The speech recognition service is unavailable.')
          break

        case 'aborted':
          break

        default:
          setError('Voice recognition failed. You can continue typing.')
      }

      setListening(false)
    }

    recognition.onend = () => {
      if (recognitionRef.current === recognition) {
        recognitionRef.current = null
        setListening(false)
      }
    }

    recognitionRef.current = recognition

    try {
      recognition.start()
      setListening(true)
    } catch {
      recognitionRef.current = null
      setListening(false)
      setError('Unable to start voice recognition.')
    }
  }

  return {
    supported,
    listening,
    error,
    start,
    stop,
    cancel,
  }
}
