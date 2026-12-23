import { FormEvent, useEffect, useRef, useState } from 'react'
import { ChatMsg, del, post, User } from '../api'

export function ChatPanel({
  msgs,
  user,
  fail,
}: {
  msgs: ChatMsg[]
  user: User | null
  fail: (e: unknown) => void
}) {
  const [text, setText] = useState('')
  const [sending, setSending] = useState(false)
  const endRef = useRef<HTMLLIElement>(null)
  const canModerate = user?.role === 'admin' || user?.role === 'moderator'

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [msgs])

  const send = async (e: FormEvent) => {
    e.preventDefault()
    if (!user) return fail(new Error('Log in to join fan chat.'))
    if (!text.trim()) return
    setSending(true)
    try {
      await post('/matches/demo/chat', { text: text.trim() })
      setText('')
    } catch (err) {
      fail(err)
    } finally {
      setSending(false)
    }
  }

  const removeMsg = async (id: number) => {
    try {
      await del(`/matches/demo/chat/${id}`)
    } catch (err) {
      fail(err)
    }
  }

  return (
    <section aria-label="Fan Chat">
      <div className="section-head">
        <h2>Fan Chat</h2>
        <span className="m">AI moderated · 5 msgs / 10s</span>
      </div>
      <ul className="chat-list" aria-live="polite">
        {msgs.length === 0 ? (
          <li className="m">No messages yet. Start the stadium roar!</li>
        ) : (
          msgs.map((m, i) => (
            <li key={m.id ?? i} className="lb-row">
              <span>
                <b>{m.name}</b>: {m.text}
              </span>
              {canModerate && m.id && (
                <button
                  type="button"
                  className="mini-btn"
                  onClick={() => removeMsg(m.id!)}
                  title="Delete message (moderator/admin)"
                >
                  ✕
                </button>
              )}
            </li>
          ))
        )}
        <li ref={endRef} aria-hidden="true" />
      </ul>
      <form onSubmit={send}>
        <input
          aria-label="Chat message"
          maxLength={200}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={user ? 'Cheer for your team…' : 'Log in to chat…'}
        />
        <button className="pri" disabled={sending}>
          {sending ? '…' : 'Send'}
        </button>
      </form>
    </section>
  )
}
