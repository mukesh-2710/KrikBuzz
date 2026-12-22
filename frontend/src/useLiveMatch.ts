import { useCallback, useEffect, useRef, useState } from 'react'
import { api, Ball } from './api'

export type ConnStatus = 'live' | 'reconnecting' | 'offline'

export function useLiveMatch(
  onBall: (b: Ball, isLiveEvent: boolean) => void,
  onEvent: (msg: any) => void
) {
  const [status, setStatus] = useState<ConnStatus>(navigator.onLine ? 'reconnecting' : 'offline')
  const [replayNotice, setReplayNotice] = useState('')
  const [simulatingGap, setSimulatingGap] = useState(false)

  const lastSeqRef = useRef(0)
  const initialSeqRef = useRef<number | null>(null)
  const wsRef = useRef<WebSocket | undefined>(undefined)
  const openSocketRef = useRef<(() => void) | null>(null)
  const gapTimerRef = useRef<number | undefined>(undefined)
  const noticeTimerRef = useRef<number | undefined>(undefined)
  const replayingFromRef = useRef<number | null>(null)
  const replayedCountRef = useRef(0)
  const manualPauseRef = useRef(false)

  const callbacksRef = useRef({ onBall, onEvent })
  callbacksRef.current = { onBall, onEvent }

  useEffect(() => {
    let retry = 0
    let disposed = false
    let reconnectTimer: number | undefined

    const openSocket = () => {
      if (disposed || manualPauseRef.current) return
      if (wsRef.current && wsRef.current.readyState <= WebSocket.OPEN) {
        wsRef.current.close()
      }
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      const ws = new WebSocket(`${proto}://${location.host}/ws?matchId=demo&since=${lastSeqRef.current}`)
      wsRef.current = ws

      ws.onopen = () => {
        retry = 0
        setStatus('live')
        if (replayingFromRef.current !== null) {
          replayedCountRef.current = 0
          window.setTimeout(() => {
            if (replayingFromRef.current !== null) {
              const count = replayedCountRef.current
              replayingFromRef.current = null
              setReplayNotice(
                count > 0
                  ? `Reconnected from #${lastSeqRef.current - count}: replayed ${count} missed ball(s) in order`
                  : 'Reconnected cleanly — 0 missed balls'
              )
              if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current)
              noticeTimerRef.current = window.setTimeout(() => setReplayNotice(''), 5500)
            }
          }, 450)
        }
      }

      ws.onmessage = (event) => {
        const msg = JSON.parse(event.data)
        if (msg.type === 'ball') {
          if (msg.seq <= lastSeqRef.current) return
          if (replayingFromRef.current !== null && msg.seq > replayingFromRef.current) {
            replayedCountRef.current += 1
          }
          lastSeqRef.current = msg.seq
          const isLive = initialSeqRef.current !== null && msg.seq > initialSeqRef.current
          callbacksRef.current.onBall(msg as Ball, isLive)
        } else if (msg.type !== 'ping') {
          callbacksRef.current.onEvent(msg)
        }
      }

      ws.onclose = () => {
        if (disposed || manualPauseRef.current) return
        setStatus(navigator.onLine ? 'reconnecting' : 'offline')
        const backoff = Math.min(1000 * 2 ** retry++, 8000)
        reconnectTimer = window.setTimeout(openSocket, backoff)
      }
    }

    openSocketRef.current = openSocket

    ;(async () => {
      try {
        const matches = await api<{ seq: number }[]>('/matches')
        const headSeq = matches[0]?.seq ?? 0
        initialSeqRef.current = headSeq
        const startFrom = Math.max(0, headSeq - 30)
        lastSeqRef.current = startFrom
        const res = await api<{ balls: Ball[] }>(`/matches/demo/balls?since=${startFrom}`)
        for (const ball of res.balls) {
          lastSeqRef.current = ball.seq
          callbacksRef.current.onBall(ball, false)
        }
      } catch {
        initialSeqRef.current = lastSeqRef.current
      }
      if (!disposed) openSocket()
    })()

    const handleOffline = () => setStatus('offline')
    const handleOnline = () => {
      if (manualPauseRef.current) return
      setStatus('reconnecting')
      if (!wsRef.current || wsRef.current.readyState === WebSocket.CLOSED) openSocket()
    }
    window.addEventListener('offline', handleOffline)
    window.addEventListener('online', handleOnline)

    return () => {
      disposed = true
      if (reconnectTimer) clearTimeout(reconnectTimer)
      if (gapTimerRef.current) clearTimeout(gapTimerRef.current)
      if (noticeTimerRef.current) clearTimeout(noticeTimerRef.current)
      wsRef.current?.close()
      window.removeEventListener('offline', handleOffline)
      window.removeEventListener('online', handleOnline)
    }
  }, [])

  const simulateReconnect = useCallback(() => {
    if (simulatingGap) return
    manualPauseRef.current = true
    setSimulatingGap(true)
    replayingFromRef.current = lastSeqRef.current
    replayedCountRef.current = 0
    setStatus('reconnecting')
    setReplayNotice(`Disconnected at ball #${lastSeqRef.current} — reconnecting in 5s…`)
    wsRef.current?.close()

    gapTimerRef.current = window.setTimeout(() => {
      manualPauseRef.current = false
      setSimulatingGap(false)
      openSocketRef.current?.()
    }, 5000)
  }, [simulatingGap])

  return { status, replayNotice, simulatingGap, simulateReconnect }
}
