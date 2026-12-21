import { FormEvent, useState } from 'react'
import { post } from '../api'

const SUGGESTIONS = [
  'Who is the top scorer?',
  'Who took the most wickets?',
  'What is the run rate?',
  'Who bowled the last over?',
]

export function AskPanel({ fail }: { fail: (e: unknown) => void }) {
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState('')
  const [loading, setLoading] = useState(false)
  const [listening, setListening] = useState(false)
  const [speakReplies, setSpeakReplies] = useState(true)

  const ask = async (query = question) => {
    const trimmed = query.trim()
    if (!trimmed) return
    setLoading(true)
    try {
      const res = await post<{ answer: string }>('/matches/demo/ask', { question: trimmed })
      setAnswer(res.answer)
      if (speakReplies && 'speechSynthesis' in window) {
        window.speechSynthesis.cancel()
        window.speechSynthesis.speak(new SpeechSynthesisUtterance(res.answer))
      }
    } catch (e) {
      fail(e)
    } finally {
      setLoading(false)
    }
  }

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    ask()
  }

  const startVoice = () => {
    const Recognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
    if (!Recognition) {
      fail(new Error('Voice input is not supported in this browser. Type your question instead.'))
      return
    }
    const rec = new Recognition()
    rec.lang = 'en-IN'
    rec.interimResults = false
    rec.onresult = (ev: any) => {
      const transcript = ev.results[0][0].transcript
      setQuestion(transcript)
      ask(transcript)
    }
    rec.onerror = () => {
      setListening(false)
      fail(new Error('Could not capture voice input. Please try again.'))
    }
    rec.onend = () => setListening(false)
    setListening(true)
    rec.start()
  }

  return (
    <section aria-label="Ask the Match AI" className="ai">
      <div className="section-head">
        <h2>Ask the Match</h2>
        <button
          type="button"
          className="mini-btn"
          aria-pressed={speakReplies}
          onClick={() => setSpeakReplies((v) => !v)}
          title="Toggle voice read-aloud"
        >
          {speakReplies ? '🔊 Voice On' : '🔇 Muted'}
        </button>
      </div>

      <div className="chip-row" aria-label="Sample questions">
        {SUGGESTIONS.map((s) => (
          <button
            key={s}
            type="button"
            className="chip-btn"
            onClick={() => {
              setQuestion(s)
              ask(s)
            }}
          >
            {s}
          </button>
        ))}
      </div>

      <form onSubmit={handleSubmit}>
        <input
          aria-label="Ask a question about the match"
          value={question}
          maxLength={200}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Who is the top scorer?"
        />
        <button className="pri" disabled={loading}>
          {loading ? '…' : 'Ask'}
        </button>
        <button
          type="button"
          className={listening ? 'voice-active' : ''}
          onClick={startVoice}
          aria-pressed={listening}
          title="Voice Ask the Match"
        >
          {listening ? 'Listening…' : '🎙️'}
        </button>
      </form>

      <div className="ask-answer" aria-live="polite">
        {answer ? (
          <p>{answer}</p>
        ) : (
          <p className="m">
            Grounded strictly in stored ball data. Questions without recorded data (like weather or toss) are refused.
          </p>
        )}
      </div>
    </section>
  )
}
