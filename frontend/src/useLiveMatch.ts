import { useEffect, useRef, useState } from 'react'
import { api, Ball } from './api'

export type ConnStatus = 'live' | 'reconnecting' | 'offline'

export function useLiveMatch(
  onBall: (b: Ball, isLiveEvent: boolean) => void,
  onEvent: (msg: any) => void
) {
  const [status, setStatus] = useState<ConnStatus>(navigator.onLine ? 'reconnecting' : 'offline')
  const lastSeqRef = useRef(0)
  const initialSeqRef = useRef<number | null>(null)
  const callbacksRef = useRef({ onBall, onEvent })
  callbacksRef.current = { onBall, onEvent }

  useEffect(() => {
    let ws: WebSocket | undefined
    let retry = 0
    let disposed = false
    let reconnectTimer: number | undefined

    const openSocket = () => {
      if (disposed) return
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      ws = new WebSocket(`${proto}://${location.host}/ws?matchId=demo&since=${lastSeqRef.current}`)

      ws.onopen = () => {
        retry = 0
        setStatus('live')
      }

      ws.onmessage = (event) => {
        const msg = JSON.parse(event.data)
        if (msg.type === 'ball') {
          if (msg.seq <= lastSeqRef.current) return
          lastSeqRef.current = msg.seq
          const isLive = initialSeqRef.current !== null && msg.seq > initialSeqRef.current
          callbacksRef.current.onBall(msg as Ball, isLive)
        } else if (msg.type !== 'ping') {
          callbacksRef.current.onEvent(msg)
        }
      }

      ws.onclose = () => {
        if (disposed) return
        setStatus(navigator.onLine ? 'reconnecting' : 'offline')
        const backoff = Math.min(1000 * 2 ** retry++, 8000)
        reconnectTimer = window.setTimeout(openSocket, backoff)
      }
    }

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
      setStatus('reconnecting')
      if (!ws || ws.readyState === WebSocket.CLOSED) openSocket()
    }
    window.addEventListener('offline', handleOffline)
    window.addEventListener('online', handleOnline)

    return () => {
      disposed = true
      if (reconnectTimer) clearTimeout(reconnectTimer)
      ws?.close()
      window.removeEventListener('offline', handleOffline)
      window.removeEventListener('online', handleOnline)
    }
  }, [])

  return status
}
