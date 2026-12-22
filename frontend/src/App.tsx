import { useCallback, useEffect, useRef, useState } from 'react'
import {
  api,
  Ball,
  Board,
  ChatMsg,
  InningsSummaryItem,
  LeaderboardEntry,
  MyPrediction,
  post,
  readCache,
  User,
  writeCache,
} from './api'
import { AdminPanel, AuthCard } from './components/AdminAuth'
import { AskPanel } from './components/AskPanel'
import { BallFeed } from './components/BallFeed'
import { ChatPanel } from './components/ChatPanel'
import { Leaderboard, PredictPanel } from './components/PredictPanel'
import { Scoreboard } from './components/Scoreboard'
import { useLiveMatch } from './useLiveMatch'

export default function App() {
  const [user, setUser] = useState<User | null>(() => readCache<User | null>('user', null))
  const [balls, setBalls] = useState<Ball[]>(() => readCache<Ball[]>('kb_cached_balls', []))
  const [board, setBoard] = useState<Board | null>(() => readCache<Board | null>('kb_cached_board', null))
  const [chat, setChat] = useState<ChatMsg[]>([])
  const [lb, setLb] = useState<LeaderboardEntry[]>(() => readCache<LeaderboardEntry[]>('kb_cached_lb', []))
  const [mine, setMine] = useState<MyPrediction[]>([])
  const [summaries, setSummaries] = useState<InningsSummaryItem[]>(() =>
    readCache<InningsSummaryItem[]>('kb_cached_summaries', [])
  )
  const [err, setErr] = useState('')
  const [wicketToast, setWicketToast] = useState('')
  const [tab, setTab] = useState('live')
  const [alertsOn, setAlertsOn] = useState<boolean>(() => localStorage.getItem('kb_wicket_alerts') === '1')
  const alertsRef = useRef(alertsOn)
  alertsRef.current = alertsOn

  const fail = useCallback((e: unknown) => {
    setErr((e as Error).message || 'Something went wrong')
    window.setTimeout(() => setErr(''), 4500)
  }, [])

  const loadBoard = useCallback(() => {
    api<Board>('/matches/demo/scoreboard')
      .then((b) => {
        setBoard(b)
        writeCache('kb_cached_board', b)
      })
      .catch(() => {})
  }, [])

  const loadLb = useCallback(() => {
    api<{ leaderboard: LeaderboardEntry[] }>('/matches/demo/leaderboard')
      .then((r) => {
        setLb(r.leaderboard)
        writeCache('kb_cached_lb', r.leaderboard)
      })
      .catch(() => {})
  }, [])

  const loadMyPreds = useCallback(() => {
    if (!localStorage.getItem('tok')) {
      setMine([])
      return
    }
    api<{ predictions: MyPrediction[] }>('/matches/demo/predictions/me')
      .then((r) => setMine(r.predictions))
      .catch(() => {})
  }, [])

  const loadSummaries = useCallback(() => {
    api<{ summaries: InningsSummaryItem[] }>('/matches/demo/summaries')
      .then((r) => {
        setSummaries(r.summaries)
        writeCache('kb_cached_summaries', r.summaries)
      })
      .catch(() => {})
  }, [])

  const triggerWicketAlert = useCallback(async (ball: Ball) => {
    const title = `WICKET! ${ball.batter} OUT!`
    const body = `${ball.bowler} strikes on ${ball.over - 1}.${ball.ball} (Ball #${ball.seq}).`
    setWicketToast(`${title} ${body}`)
    window.setTimeout(() => setWicketToast(''), 5500)

    if (!alertsRef.current || typeof Notification === 'undefined' || Notification.permission !== 'granted') {
      return
    }
    try {
      const reg = await navigator.serviceWorker?.getRegistration()
      if (reg && 'showNotification' in reg) {
        await reg.showNotification(title, {
          body,
          icon: '/icon.svg',
          badge: '/icon.svg',
          tag: `wicket-${ball.seq}`,
        })
      } else {
        new Notification(title, { body, icon: '/icon.svg' })
      }
    } catch {
      // Ignore notification permission errors in restricted contexts
    }
  }, [])

  const { status, replayNotice, simulatingGap, simulateReconnect } = useLiveMatch(
    (ball, isLiveEvent) => {
      setBalls((prev) => {
        const withoutDup = prev.filter((x) => x.seq !== ball.seq)
        const next = [ball, ...withoutDup].sort((a, b) => b.seq - a.seq).slice(0, 80)
        writeCache('kb_cached_balls', next.slice(0, 30))
        return next
      })
      if (ball.scoreboard) {
        setBoard(ball.scoreboard)
        writeCache('kb_cached_board', ball.scoreboard)
      } else if (isLiveEvent) {
        loadBoard()
      }
      if (isLiveEvent && ball.wicket) {
        triggerWicketAlert(ball)
      }
    },
    (msg) => {
      if (msg.type === 'commentary') {
        setBalls((prev) => prev.map((b) => (b.seq === msg.seq ? { ...b, commentary: msg.text } : b)))
      } else if (msg.type === 'chat') {
        setChat((prev) => [...prev, msg].slice(-80))
      } else if (msg.type === 'leaderboard') {
        loadLb()
        loadMyPreds()
      } else if (msg.type === 'innings_summary') {
        loadSummaries()
      }
    }
  )

  useEffect(() => {
    api<{ messages: ChatMsg[] }>('/matches/demo/chat')
      .then((r) => setChat(r.messages))
      .catch(() => {})
    loadBoard()
    loadLb()
    loadSummaries()
    loadMyPreds()
  }, [loadBoard, loadLb, loadSummaries, loadMyPreds])

  const toggleAlerts = async () => {
    if (alertsOn) {
      setAlertsOn(false)
      localStorage.setItem('kb_wicket_alerts', '0')
      return
    }
    if (typeof Notification === 'undefined') {
      fail(new Error('Notifications are not supported in this browser.'))
      return
    }
    const perm = await Notification.requestPermission()
    if (perm !== 'granted') {
      fail(new Error('Notification permission denied. In-app wicket alerts remain active.'))
      return
    }
    setAlertsOn(true)
    localStorage.setItem('kb_wicket_alerts', '1')
    try {
      const reg = await navigator.serviceWorker?.ready
      const sub = await reg?.pushManager?.getSubscription()
      if (sub) {
        await post('/push/subscribe', { matchId: 'demo', subscription: sub.toJSON() })
      }
    } catch {
      // VAPID push server optional; SW local notifications still active
    }
  }

  const logout = () => {
    localStorage.removeItem('tok')
    localStorage.removeItem('user')
    setUser(null)
    setMine([])
  }

  const tabs = ['live', 'predict', 'chat', 'ask', ...(user?.role === 'admin' ? ['admin'] : [])]

  return (
    <div className="app">
      <header>
        <div className="brand">
          <h1>
            KRIK<b>BUZZ</b> LIVE
          </h1>
          <span className={'pill ' + status} role="status">
            {status === 'live'
              ? `Live · Ball #${balls[0]?.seq ?? board?.lastSeq ?? 0}`
              : status === 'offline'
                ? 'Offline · Cached Scorecard'
                : 'Reconnecting · Replaying missed balls'}
          </span>
        </div>

        <div className="header-actions">
          <button
            type="button"
            className="mini-btn"
            disabled={simulatingGap}
            onClick={simulateReconnect}
            title="Disconnect WebSocket for 5 seconds and verify lossless replay"
          >
            {simulatingGap ? 'Replaying in 5s…' : '↻ Simulate Reconnect'}
          </button>
          <button
            type="button"
            className={'mini-btn ' + (alertsOn ? 'alerts-on' : '')}
            onClick={toggleAlerts}
            aria-pressed={alertsOn}
          >
            {alertsOn ? '🔔 Wicket Alerts On' : '🔕 Wicket Alerts'}
          </button>
          {user ? (
            <>
              <span className="m user-pill">
                {user.name} ({user.role})
              </span>
              <button type="button" className="mini-btn" onClick={logout}>
                Log out
              </button>
            </>
          ) : (
            <button type="button" className="mini-btn" onClick={() => setTab('predict')}>
              Sign in
            </button>
          )}
        </div>
      </header>

      {err && (
        <div className="err" role="alert">
          {err}
        </div>
      )}

      {replayNotice && (
        <div className="replay-banner" role="status" aria-live="polite">
          ⚡ {replayNotice}
        </div>
      )}

      {wicketToast && (
        <div className="wicket-toast" role="status" aria-live="assertive">
          🏏 {wicketToast}
        </div>
      )}

      <nav aria-label="Primary sections">
        {tabs.map((t) => (
          <button
            key={t}
            type="button"
            aria-current={tab === t ? 'page' : undefined}
            onClick={() => setTab(t)}
          >
            {t}
          </button>
        ))}
      </nav>

      <main>
        <div className={'col ' + (tab === 'live' ? 'on' : '')}>
          <Scoreboard board={board} summaries={summaries} isOffline={status === 'offline'} />
          <BallFeed balls={balls} />
        </div>

        <div className={'col ' + (tab === 'predict' ? 'on' : '')}>
          {!user && (
            <AuthCard
              onUser={(u) => {
                setUser(u)
                loadMyPreds()
              }}
              fail={fail}
            />
          )}
          <PredictPanel
            user={user}
            board={board}
            mine={mine}
            onPredicted={loadMyPreds}
            fail={fail}
          />
          <Leaderboard lb={lb} />
        </div>

        <div className={'col ' + (tab === 'chat' || tab === 'ask' || tab === 'admin' ? 'on' : '')}>
          <div className={tab === 'ask' ? '' : 'desktop-only-block'}>
            <AskPanel fail={fail} />
          </div>
          <div className={tab === 'chat' ? '' : 'desktop-only-block'}>
            <ChatPanel msgs={chat} user={user} fail={fail} />
          </div>
          {user?.role === 'admin' && (
            <div className={tab === 'admin' ? '' : 'desktop-only-block'}>
              <AdminPanel onStepped={loadBoard} fail={fail} />
            </div>
          )}
        </div>
      </main>
    </div>
  )
}
