import { FormEvent, useCallback, useEffect, useState } from 'react'
import { api, post, ServiceStatus, User } from '../api'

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
  const [health, setHealth] = useState<ServiceStatus | null>(null)
  const [busy, setBusy] = useState(false)

  const loadStatus = useCallback(() => {
    api<ServiceStatus>('/status').then(setHealth).catch(() => {})
  }, [])

  useEffect(() => {
    loadStatus()
  }, [loadStatus])

  const runAction = async (action: 'start' | 'stop' | 'step') => {
    setBusy(true)
    try {
      await post('/matches/demo/simulate', { action })
      loadStatus()
      if (action === 'step') onStepped()
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="Admin Simulator Control">
      <div className="section-head">
        <h2>Admin &amp; Live Health</h2>
        <button type="button" className="mini-btn" onClick={loadStatus}>
          Refresh
        </button>
      </div>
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
      {health ? (
        <div className="health-grid">
          <div>
            <span className="m">Simulator</span>
            <b>{health.simRunning ? 'Running' : 'Paused'} · #{health.seq}</b>
          </div>
          <div>
            <span className="m">WS Clients</span>
            <b>{health.clients}</b>
          </div>
          <div>
            <span className="m">Redis Pub/Sub</span>
            <b>{health.redis ? 'enabled' : 'in-memory fallback'}</b>
          </div>
          <div>
            <span className="m">AI Provider</span>
            <b>{health.aiProvider === 'fallback' ? 'deterministic fallback' : health.aiProvider}</b>
          </div>
        </div>
      ) : (
        <p className="m">Server enforces admin role on POST /api/matches/demo/simulate.</p>
      )}
    </section>
  )
}
