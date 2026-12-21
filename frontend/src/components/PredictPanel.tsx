import { useEffect, useState } from 'react'
import { Board, LeaderboardEntry, MyPrediction, post, User } from '../api'

export function PredictPanel({
  user,
  board,
  mine,
  onPredicted,
  fail,
}: {
  user: User | null
  board: Board | null
  mine: MyPrediction[]
  onPredicted: () => void
  fail: (e: unknown) => void
}) {
  const currentInn = board?.innings || 1
  const currentOver = board?.currentOver || 1
  const suggestedOver = Math.min(20, currentOver + 1)
  const [innings, setInnings] = useState(currentInn)
  const [over, setOver] = useState(suggestedOver)
  const [bucket, setBucket] = useState('')
  const [statusMsg, setStatusMsg] = useState('')
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    setInnings(currentInn)
    setOver((prev) => (prev <= currentOver && currentOver < 20 ? currentOver + 1 : prev))
  }, [currentInn, currentOver])

  const isLocked = innings < currentInn || (innings === currentInn && over <= currentOver && (board?.legalBalls ?? 0) > 0)

  const submit = async () => {
    if (!user) return fail(new Error('Log in or sign up above to submit predictions.'))
    if (!bucket) return fail(new Error('Pick a runs bucket (0-5, 6-10, or 11+) first.'))
    setSubmitting(true)
    try {
      await post('/matches/demo/predictions', { innings, over, bucket })
      setStatusMsg(`Locked in: ${bucket} for Innings ${innings}, Over ${over}`)
      setBucket('')
      onPredicted()
    } catch (e) {
      fail(e)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <section aria-label="Over predictions">
      <div className="section-head">
        <h2>Predict Next Over</h2>
        <span className={'lock-pill ' + (isLocked ? 'locked' : 'open')}>
          {isLocked ? 'Locked' : 'Open'}
        </span>
      </div>

      <div className="row pred-inputs">
        <label className="field">
          <span className="m">Innings</span>
          <input
            type="number"
            min={currentInn}
            max={currentInn + 1}
            value={innings}
            onChange={(e) => setInnings(Math.max(1, Number(e.target.value) || 1))}
          />
        </label>
        <label className="field">
          <span className="m">Over (1–20)</span>
          <input
            type="number"
            min={1}
            max={20}
            value={over}
            onChange={(e) => setOver(Math.min(20, Math.max(1, Number(e.target.value) || 1)))}
          />
        </label>
      </div>

      <div className="row" role="group" aria-label="Runs bucket">
        {(['0-5', '6-10', '11+'] as const).map((x) => (
          <button key={x} type="button" aria-pressed={bucket === x} onClick={() => setBucket(x)}>
            {x} runs
          </button>
        ))}
      </div>

      <button type="button" className="pri full" disabled={submitting} onClick={submit}>
        {submitting ? 'Submitting…' : `Lock Prediction (Inn ${innings}, Ov ${over})`}
      </button>

      <p className="m" aria-live="polite">
        {statusMsg || 'Exact bucket = 10 pts, adjacent = 3 pts. Locks automatically when the over starts.'}
      </p>

      {mine.length > 0 && (
        <div className="my-preds">
          <div className="m"><b>Your predictions</b></div>
          <ul className="compact-list">
            {mine.slice(0, 5).map((p) => (
              <li key={`${p.innings}-${p.over}`}>
                Inn {p.innings} Ov {p.over}: <b>{p.bucket}</b>{' '}
                <span className="m">
                  {p.points === null ? '(pending)' : `→ +${p.points} pts`}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}

export function Leaderboard({ lb }: { lb: LeaderboardEntry[] }) {
  return (
    <section aria-label="Prediction Leaderboard">
      <div className="section-head">
        <h2>Leaderboard</h2>
        <span className="m">{lb.length} fan(s)</span>
      </div>
      {lb.length === 0 ? (
        <p className="m">No predictions scored yet. Predict an upcoming over to climb the board.</p>
      ) : (
        <ol className="lb-list">
          {lb.map((u) => (
            <li key={u.userId} className="lb-row">
              <span>
                <b className="rank-badge">#{u.rank}</b> {u.name}
              </span>
              <span>
                <b>{u.points} pts</b> <span className="m">({u.correct} exact)</span>
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
