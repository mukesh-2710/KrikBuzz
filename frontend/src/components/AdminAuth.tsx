import { FormEvent, useCallback, useEffect, useState } from 'react'
import { AdminUserItem, api, AuditLogItem, patch, post, ServiceStatus, User } from '../api'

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
              placeholder="CricketFan99"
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
          <span className="m">Password (8+ chars, upper/lower/digit)</span>
          <input
            required
            type="password"
            minLength={8}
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
  const [users, setUsers] = useState<AdminUserItem[]>([])
  const [logs, setLogs] = useState<AuditLogItem[]>([])
  const [intervalInput, setIntervalInput] = useState('3')
  const [busy, setBusy] = useState(false)

  const loadAll = useCallback(() => {
    api<ServiceStatus>('/status')
      .then((s) => {
        setHealth(s)
        if (s.simInterval) setIntervalInput(String(s.simInterval))
      })
      .catch(fail)
    api<{ users: AdminUserItem[] }>('/admin/users')
      .then((r) => setUsers(r.users))
      .catch(() => {})
    api<{ logs: AuditLogItem[] }>('/admin/audit-logs')
      .then((r) => setLogs(r.logs))
      .catch(() => {})
  }, [fail])

  useEffect(() => {
    loadAll()
  }, [loadAll])

  const runAction = async (action: 'start' | 'stop' | 'step') => {
    setBusy(true)
    try {
      await post('/matches/demo/simulate', { action })
      loadAll()
      if (action === 'step') onStepped()
    } catch (e) {
      fail(e)
    } finally {
      setBusy(false)
    }
  }

  const updateInterval = async (e: FormEvent) => {
    e.preventDefault()
    const val = Number(intervalInput)
    if (!Number.isFinite(val) || val < 0.2 || val > 30) {
      return fail(new Error('Interval must be between 0.2 and 30 seconds.'))
    }
    try {
      await post('/admin/config', { simInterval: val })
      loadAll()
    } catch (err) {
      fail(err)
    }
  }

  const setRole = async (uid: number, role: string) => {
    try {
      await patch(`/admin/users/${uid}/role`, { role })
      loadAll()
    } catch (err) {
      fail(err)
    }
  }

  const modUser = async (uid: number, action: 'ban' | 'unban' | 'mute' | 'unmute') => {
    try {
      await post(`/admin/users/${uid}/moderate`, { action, minutes: 15 })
      loadAll()
    } catch (err) {
      fail(err)
    }
  }

  return (
    <>
      <section aria-label="Admin Simulator Control">
        <div className="section-head">
          <h2>Admin &amp; Live Health</h2>
          <button type="button" className="mini-btn" onClick={loadAll}>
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

        <form onSubmit={updateInterval} style={{ marginTop: 8 }}>
          <input
            aria-label="Ball interval seconds"
            type="number"
            step="0.5"
            min={0.2}
            max={30}
            value={intervalInput}
            onChange={(e) => setIntervalInput(e.target.value)}
          />
          <button type="submit">Set Interval (s)</button>
        </form>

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
              <b className={!health.redis ? 'warn-text' : 'ok-text'}>
                {health.redis ? 'enabled' : 'degraded (in-memory fallback)'}
              </b>
            </div>
            <div>
              <span className="m">AI Provider</span>
              <b className={health.aiProvider === 'fallback' ? 'warn-text' : 'ok-text'}>
                {health.aiProvider === 'fallback' ? 'fallback mode (deterministic)' : health.aiProvider}
              </b>
            </div>
          </div>
        ) : (
          <p className="m">Server enforces admin role on /api/status and /api/matches/demo/simulate.</p>
        )}
      </section>

      <section aria-label="User Role and Moderation">
        <h2>Users &amp; Roles ({users.length})</h2>
        {users.length === 0 ? (
          <p className="m">No users loaded.</p>
        ) : (
          <ul className="compact-list">
            {users.map((u) => (
              <li key={u.id} className="audit-row">
                <div>
                  <b>{u.name}</b> <span className="m">({u.email})</span>
                  <div className="m">
                    Role: <b>{u.role}</b>
                    {u.isBanned ? ' · BANNED' : ''}
                    {u.mutedUntil ? ' · MUTED' : ''}
                  </div>
                </div>
                <div className="row" style={{ flex: 'none' }}>
                  <button
                    type="button"
                    className="mini-btn"
                    onClick={() => setRole(u.id, u.role === 'fan' ? 'moderator' : 'fan')}
                    disabled={u.role === 'admin'}
                  >
                    {u.role === 'moderator' ? 'Set Fan' : 'Set Mod'}
                  </button>
                  <button
                    type="button"
                    className="mini-btn"
                    onClick={() => modUser(u.id, u.mutedUntil ? 'unmute' : 'mute')}
                    disabled={u.role === 'admin'}
                  >
                    {u.mutedUntil ? 'Unmute' : 'Mute'}
                  </button>
                  <button
                    type="button"
                    className="mini-btn"
                    onClick={() => modUser(u.id, u.isBanned ? 'unban' : 'ban')}
                    disabled={u.role === 'admin'}
                  >
                    {u.isBanned ? 'Unban' : 'Ban'}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-label="Admin Audit Logs">
        <h2>Audit Logs ({logs.length})</h2>
        {logs.length === 0 ? (
          <p className="m">No admin/moderation events logged yet.</p>
        ) : (
          <ul className="feed-list">
            {logs.slice(0, 30).map((log) => (
              <li key={log.id} style={{ fontSize: 12 }}>
                <div>
                  <b>{log.action}</b> · <span className="m">{log.target}</span> ·{' '}
                  <span className={log.outcome === 'success' ? 'ok-text' : 'warn-text'}>{log.outcome}</span>
                </div>
                <div className="m">
                  {log.actorEmail} ({log.actorRole}) · {new Date(log.createdAt).toLocaleTimeString()}
                  {log.detail ? ` · ${log.detail}` : ''}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </>
  )
}
