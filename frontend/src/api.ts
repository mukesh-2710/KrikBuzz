export type Ball = {
  type?: 'ball'
  seq: number
  matchId?: string
  innings: number
  over: number
  ball: number
  batter: string
  bowler: string
  kind: string
  batRuns?: number
  extras?: number
  total: number
  wicket: boolean
  legal?: boolean
  commentary: string | null
  scoreboard?: Board
}

export type BatterStat = {
  name: string
  runs: number
  balls: number
  fours: number
  sixes: number
  strikeRate: number
  out: boolean
  dismissedBy: string | null
}

export type BowlerStat = {
  name: string
  legal: number
  overs: string
  runs: number
  wickets: number
  economy: number
}

export type OverSummary = {
  over: number
  runs: number
  wickets: number
  legalBalls: number
  bowler: string
  cumRuns?: number
}

export type RecentBallChip = {
  seq: number
  over: number
  ball: number
  label: string
  total: number
  wicket: boolean
  kind: string
}

export type Board = {
  innings: number
  battingTeam: string
  bowlingTeam: string
  runs: number
  wickets: number
  legalBalls: number
  overs: string
  currentOver: number
  runRate: number
  target: number | null
  requiredRate: number | null
  extras: number
  batters: BatterStat[]
  bowlers: BowlerStat[]
  overSummary: OverSummary[]
  prevOverSummary?: OverSummary[]
  recentBalls: RecentBallChip[]
  fallOfWickets: { wicket: number; score: number; over: string; batter: string; bowler: string }[]
  lastSeq: number
}

export type User = {
  id: number
  name: string
  email: string
  role: string
}

export type ChatMsg = {
  id?: number
  name: string
  text: string
  at?: string
}

export type LeaderboardEntry = {
  rank: number
  userId: number
  name: string
  points: number
  correct: number
}

export type MyPrediction = {
  innings: number
  over: number
  bucket: string
  points: number | null
}

export type InningsSummaryItem = {
  innings: number
  score: string
  highlights: string[]
  createdAt?: string
}

export type ServiceStatus = {
  status: string
  instance: string
  redis: boolean
  aiProvider: string
  simRunning: boolean
  seq: number
  clients: number
}

export async function api<T = any>(path: string, opts: RequestInit = {}): Promise<T> {
  const token = localStorage.getItem('tok')
  const res = await fetch('/api' + path, {
    ...opts,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
      ...(opts.headers || {}),
    },
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new Error(typeof data.detail === 'string' ? data.detail : `Request failed (${res.status})`)
  }
  return data
}

export const post = <T = any>(path: string, body: unknown) =>
  api<T>(path, { method: 'POST', body: JSON.stringify(body) })

export function readCache<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key)
    return raw ? (JSON.parse(raw) as T) : fallback
  } catch {
    return fallback
  }
}

export function writeCache(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value))
  } catch {
    // Ignore storage quota errors
  }
}
