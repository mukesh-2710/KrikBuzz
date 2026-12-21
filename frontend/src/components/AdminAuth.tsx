import { FormEvent, useState } from 'react'
import { post, User } from '../api'

export function AuthCard({
  onUser,
  fail,
}: {
  onUser: (u: User) => void
  fail: (e: unknown) => void
}) {
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const payload =
        mode === 'signup'
          ? { email: email.trim(), password, name: name.trim() || 'Fan' }
          : { email: email.trim(), password }
      const res = await post<{ token: string; user: User }>(`/auth/${mode}`, payload)
      localStorage.setItem('tok', res.token)
      localStorage.setItem('user', JSON.stringify(res.user))
      onUser(res.user)
    } catch (err) {
      fail(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="Account sign in">
      <div className="section-head">
        <h2>{mode === 'login' ? 'Fan Login' : 'Create Fan Account'}</h2>
        <div className="row" style={{ flex: 'none' }}>
          <button
            type="button"
            className="mini-btn"
            aria-pressed={mode === 'login'}
            onClick={() => setMode('login')}
          >
            Log in
          </button>
          <button
            type="button"
            className="mini-btn"
            aria-pressed={mode === 'signup'}
            onClick={() => setMode('signup')}
          >
            Sign up
          </button>
        </div>
      </div>

      <form className="auth-form" onSubmit={submit}>
        {mode === 'signup' && (
          <label className="field">
            <span className="m">Display Name</span>
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="ViratFan99"
            />
          </label>
        )}
        <label className="field">
          <span className="m">Email</span>
          <input
            required
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="fan@example.com"
          />
        </label>
        <label className="field">
          <span className="m">Password (6+ chars)</span>
          <input
            required
            type="password"
            minLength={6}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="••••••••"
          />
        </label>
        <button className="pri full" disabled={busy}>
          {busy ? 'Please wait…' : mode === 'login' ? 'Log in' : 'Sign up'}
        </button>
      </form>
    </section>
  )
}

export function AdminPanel({
  onStepped,
  fail,
}: {
  onStepped: () => void
  fail: (e: unknown) => void
}) {
  const [status, setStatus] = useState<{ running: boolean; seq: number; clients: number } | null>(null)
  const [busy, setBusy] = useState(false)

  const runAction = async (action: 'start' | 'stop' | 'step') => {
    setBusy(true)
    try {
      const res = await post('/matches/demo/simulate', { action })
      setStatus(res)
      if (action === 'step') onStepped()
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="Admin Simulator Control">
      <h2>Admin Simulator Control</h2>
      <div className="row">
        <button type="button" className="pri" disabled={busy} onClick={() => runAction('start')}>
          Start
        </button>
        <button type="button" disabled={busy} onClick={() => runAction('stop')}>
          Stop
        </button>
        <button type="button" disabled={busy} onClick={() => runAction('step')}>
          +1 Ball
        </button>
      </div>
      <p className="m">
        {status
          ? `Running: ${status.running} · Seq #${status.seq} · Connected sockets: ${status.clients}`
          : 'Server enforces admin role on POST /api/matches/demo/simulate.'}
      </p>
    </section>
  )
}
