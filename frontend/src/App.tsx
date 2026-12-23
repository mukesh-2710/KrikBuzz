import { useCallback, useEffect, useRef, useState } from 'react'
import {
  api,
  Ball,
  Board,
  ChatMsg,
  InningsSummaryItem,
  LeaderboardEntry,
  MatchInfoData,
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
import { MatchInfo } from './components/MatchInfo'
import { Leaderboard, PredictPanel } from './components/PredictPanel'
import { ProfilePanel } from './components/ProfilePanel'
import { LiveSummaryCard, Scoreboard } from './components/Scoreboard'
import { useLiveMatch } from './useLiveMatch'

type MatchTab =
  | 'live'
  | 'commentary'
  | 'scorecard'
  | 'info'
  | 'predictions'
  | 'chat'
  | 'ask'
  | 'profile'
  | 'admin'

const TAB_LABELS: Record<MatchTab, string> = {
  live: 'Live',
  commentary: 'Commentary',
  scorecard: 'Scorecard',
  info: 'Match Info',
  predictions: 'Predictions',
  chat: 'Fan Chat',
  ask: 'Ask Match AI',
  profile: 'Profile',
  admin: 'Admin',
}

export default function App() {
  const [user, setUser] = useState<User | null>(() => readCache<User | null>('user', null))
  const [balls, setBalls] = useState<Ball[]>(() => readCache<Ball[]>('kb_cached_balls', []))
  const [board, setBoard] = useState<Board | null>(() => readCache<Board | null>('kb_cached_board', null))
  const [matchInfo, setMatchInfo] = useState<MatchInfoData | null>(() =>
    readCache<MatchInfoData | null>('kb_cached_info', null)
  )
  const [chat, setChat] = useState<ChatMsg[]>([])
  const [lb, setLb] = useState<LeaderboardEntry[]>(() => readCache<LeaderboardEntry[]>('kb_cached_lb', []))
  const [mine, setMine] = useState<MyPrediction[]>([])
  const [summaries, setSummaries] = useState<InningsSummaryItem[]>(() =>
    readCache<InningsSummaryItem[]>('kb_cached_summaries', [])
  )
  const [err, setErr] = useState('')
  const [wicketToast, setWicketToast] = useState('')
  const [tab, setTab] = useState<MatchTab>('live')
  const [alertsOn, setAlertsOn] = useState<boolean>(() => localStorage.getItem('kb_wicket_alerts') === '1')
  const alertsRef = useRef(alertsOn)
  alertsRef.current = alertsOn

  const fail = useCallback((e: unknown) => {
    const message = e instanceof Error ? e.message : String(e || 'Something went wrong')
    setErr(message)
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

  const loadInfo = useCallback(() => {
    api<MatchInfoData[]>('/matches')
      .then((list) => {
        if (list[0]) {
          setMatchInfo(list[0])
          writeCache('kb_cached_info', list[0])
        }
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
      // Ignore notification errors in restricted contexts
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
        void triggerWicketAlert(ball)
      }
    },
    (msg) => {
      if (msg.type === 'commentary') {
        setBalls((prev) => prev.map((b) => (b.seq === msg.seq ? { ...b, commentary: msg.text } : b)))
      } else if (msg.type === 'chat') {
        setChat((prev) => [...prev, msg].slice(-80))
      } else if (msg.type === 'chat_delete') {
        setChat((prev) => prev.filter((m) => m.id !== msg.id))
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
    loadInfo()
    loadLb()
    loadSummaries()
    loadMyPreds()
  }, [loadBoard, loadInfo, loadLb, loadSummaries, loadMyPreds])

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
    try {
      const perm = await Notification.requestPermission()
      if (perm !== 'granted') {
        fail(new Error('Notification permission denied. In-app wicket alerts remain active.'))
        return
      }
      setAlertsOn(true)
      localStorage.setItem('kb_wicket_alerts', '1')
      const reg = await navigator.serviceWorker?.ready
      const sub = await reg?.pushManager?.getSubscription()
      if (sub) {
        await post('/push/subscribe', { matchId: 'demo', subscription: sub.toJSON() })
      }
    } catch {
      // Optional VAPID subscription; local SW notification remains active
    }
  }

  const logout = () => {
    localStorage.removeItem('tok')
    localStorage.removeItem('user')
    setUser(null)
    setMine([])
    if (tab === 'admin') setTab('live')
  }

  const tabs: MatchTab[] = [
    'live',
    'commentary',
    'scorecard',
    'info',
    'predictions',
    'chat',
    'ask',
    'profile',
    ...(user?.role === 'admin' ? (['admin'] as MatchTab[]) : []),
  ]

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
            onClick={() => void toggleAlerts()}
            aria-pressed={alertsOn}
          >
            {alertsOn ? '🔔 Wicket Alerts On' : '🔕 Wicket Alerts'}
          </button>
          {user ? (
            <>
              <button
                type="button"
                className="mini-btn user-pill"
                onClick={() => setTab('profile')}
                title="Open your fan profile"
              >
                {user.name} ({user.role})
              </button>
              <button type="button" className="mini-btn" onClick={logout}>
                Log out
              </button>
            </>
          ) : (
            <button type="button" className="mini-btn" onClick={() => setTab('profile')}>
              Sign in
            </button>
          )}
        </div>
      </header>

      <div className="match-tabs" role="tablist" aria-label="Match Center Sections">
        {tabs.map((t) => (
          <button
            key={t}
            type="button"
            role="tab"
            aria-selected={tab === t}
            aria-current={tab === t ? 'page' : undefined}
            className={'tab-btn ' + (tab === t ? 'active' : '')}
            onClick={() => setTab(t)}
          >
            {TAB_LABELS[t]}
          </button>
        ))}
      </div>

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

      <main className="center-layout">
        <div className="center-primary">
          {tab === 'live' && (
            <>
              <LiveSummaryCard board={board} isOffline={status === 'offline'} />
              <BallFeed balls={balls.slice(0, 8)} />
            </>
          )}
          {tab === 'commentary' && <BallFeed balls={balls} />}
          {tab === 'scorecard' && (
            <Scoreboard board={board} summaries={summaries} isOffline={status === 'offline'} />
          )}
          {tab === 'info' && <MatchInfo info={matchInfo} board={board} connStatus={status} />}
          {tab === 'predictions' && (
            <>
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
            </>
          )}
          {tab === 'chat' && <ChatPanel msgs={chat} user={user} fail={fail} />}
          {tab === 'ask' && <AskPanel fail={fail} />}
          {tab === 'profile' && (
            <ProfilePanel
              user={user}
              onUser={(u) => {
                setUser(u)
                loadMyPreds()
              }}
              fail={fail}
            />
          )}
          {tab === 'admin' && user?.role === 'admin' && (
            <AdminPanel onStepped={loadBoard} fail={fail} />
          )}
        </div>

        <aside className="center-sidebar" aria-label="Live Engagement">
          {tab !== 'ask' && <AskPanel fail={fail} />}
          {tab !== 'chat' && <ChatPanel msgs={chat} user={user} fail={fail} />}
          {tab !== 'predictions' && <Leaderboard lb={lb} />}
        </aside>
      </main>
    </div>
  )
}
