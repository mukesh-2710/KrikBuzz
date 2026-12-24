import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useLiveMatch } from '../useLiveMatch'

vi.mock('../api', () => ({
  api: vi.fn(async (path: string) => {
    if (path === '/matches') return [{ seq: 10 }]
    if (path.includes('/balls?since=')) return { balls: [{ seq: 8 }, { seq: 9 }, { seq: 10 }] }
    throw new Error(`unexpected path ${path}`)
  }),
}))

class MockWebSocket {
  static OPEN = 1
  static CLOSED = 3
  readyState = 0
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onclose: (() => void) | null = null
  constructor(public url: string) {
    setTimeout(() => {
      this.readyState = MockWebSocket.OPEN
      this.onopen?.()
    }, 0)
  }
  close() {
    this.readyState = MockWebSocket.CLOSED
    this.onclose?.()
  }
  emit(msg: unknown) {
    this.onmessage?.({ data: JSON.stringify(msg) })
  }
}

describe('useLiveMatch', () => {
  beforeEach(() => {
    vi.stubGlobal('WebSocket', MockWebSocket)
  })

  it('deduplicates replay and live sequences', async () => {
    const onBall = vi.fn()
    const onEvent = vi.fn()
    renderHook(() => {
      const live = useLiveMatch(onBall, onEvent)
      return live
    })

    await waitFor(() => expect(onBall).toHaveBeenCalled())
    const seqs = onBall.mock.calls.map((call) => call[0].seq)
    expect(seqs).toEqual([8, 9, 10])
  })

  it('provides reconnect controls', async () => {
    const onBall = vi.fn()
    const onEvent = vi.fn()
    const { result } = renderHook(() => useLiveMatch(onBall, onEvent))

    await waitFor(() => expect(result.current.status).toBe('live'))
    act(() => result.current.simulateReconnect())
    expect(result.current.simulatingGap).toBe(true)
  })
})
