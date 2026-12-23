import { Board, InningsSummaryItem } from '../api'

export function LiveSummaryCard({
  board,
  isOffline,
}: {
  board: Board | null
  isOffline: boolean
}) {
  if (!board) {
    return (
      <section aria-label="Scoreboard loading">
        <div className="skel" aria-busy="true" />
      </section>
    )
  }

  const maxOverRuns = Math.max(12, ...board.overSummary.map((o) => o.runs))
  const activeBatters = board.batters.filter((b) => !b.out)
  const leadBowler = board.bowlers.length > 0 ? board.bowlers[board.bowlers.length - 1] : null

  return (
    <section aria-label="Live Match Summary" aria-live="polite" className="card-score">
      {board.matchComplete && board.matchResult && (
        <div className="result-banner" role="status">
          🏆 Match Complete · {board.matchResult} (Demo loops into next innings automatically)
        </div>
      )}

      <div className="score-top">
        <div>
          <div className="eyebrow">
            {board.battingTeam} vs {board.bowlingTeam} · Innings {board.innings}
            {isOffline ? ' · Offline Snapshot' : ''}
          </div>
          <div className="big">
            {board.runs}/{board.wickets} <span className="ov">({board.overs} ov)</span>
          </div>
        </div>
        <div className="rate-box">
          <div>
            <span className="m">CRR</span> <b>{board.runRate.toFixed(2)}</b>
          </div>
          {board.target !== null && (
            <div>
              <span className="m">Target</span> <b>{board.target}</b>
            </div>
          )}
          {board.requiredRate !== null && (
            <div>
              <span className="m">RRR</span> <b>{board.requiredRate.toFixed(2)}</b>
            </div>
          )}
        </div>
      </div>

      {board.target !== null && !board.matchComplete && (
        <p className="chase-line">
          Need {Math.max(0, board.target - board.runs)} run(s) from {Math.max(0, 120 - board.legalBalls)} ball(s)
        </p>
      )}

      <div className="mini-creases">
        {activeBatters.map((bat) => (
          <span key={bat.name} className="crease-pill">
            🏏 {bat.name}* <b>{bat.runs}</b> ({bat.balls})
          </span>
        ))}
        {leadBowler && (
          <span className="crease-pill">
            ⚾ {leadBowler.name} <b>{leadBowler.wickets}/{leadBowler.runs}</b> ({leadBowler.overs})
          </span>
        )}
      </div>

      {board.recentBalls.length > 0 && (
        <div className="recent-strip" aria-label="Recent deliveries">
          <span className="m">Recent:</span>
          {board.recentBalls.map((rb) => (
            <span
              key={rb.seq}
              className={
                'chip ' +
                (rb.wicket
                  ? 'chip-w'
                  : rb.total >= 6
                    ? 'chip-6'
                    : rb.total >= 4
                      ? 'chip-4'
                      : rb.kind === 'wd' || rb.kind === 'nb'
                        ? 'chip-ex'
                        : '')
              }
              title={`Over ${rb.over - 1}.${rb.ball}`}
            >
              {rb.label}
            </span>
          ))}
        </div>
      )}

      {board.overSummary.length > 0 && (
        <div className="worm-wrap" aria-label={`Runs per over across ${board.overSummary.length} overs`}>
          <div className="section-head" style={{ marginBottom: 4 }}>
            <span className="m">Runs by over &amp; chase pace</span>
            {board.prevOverSummary && board.prevOverSummary.length > 0 && (
              <span className="m">
                <span style={{ color: 'var(--green)' }}>● Inn {board.innings}</span> ·{' '}
                <span style={{ color: 'var(--muted)' }}>-- Inn {board.innings - 1}</span>
              </span>
            )}
          </div>
          <div className="over-bars">
            {board.overSummary.slice(-12).map((ov) => {
              const h = Math.max(12, Math.round((ov.runs / maxOverRuns) * 44))
              return (
                <div
                  key={ov.over}
                  className="over-col"
                  title={`Over ${ov.over}: ${ov.runs} runs, ${ov.wickets} wkt (${ov.bowler})`}
                >
                  <div className="over-bar-track">
                    <div className={'over-bar ' + (ov.wickets > 0 ? 'has-w' : '')} style={{ height: `${h}px` }} />
                  </div>
                  <span className="over-lbl">{ov.over}</span>
                </div>
              )
            })}
          </div>
          <ChaseSparkline current={board.overSummary} previous={board.prevOverSummary} />
        </div>
      )}
    </section>
  )
}

export function Scoreboard({
  board,
  summaries,
  isOffline,
}: {
  board: Board | null
  summaries: InningsSummaryItem[]
  isOffline: boolean
}) {
  if (!board) {
    return (
      <section aria-label="Scorecard loading">
        <div className="skel" aria-busy="true" />
      </section>
    )
  }

  const activeBatters = board.batters.filter((b) => !b.out)
  const completedBatters = board.batters.filter((b) => b.out)
  const orderedBatters = [...activeBatters, ...completedBatters]
  const ex = board.extrasDetail

  return (
    <>
      <section aria-label="Detailed Scorecard" aria-live="polite" className="card-score">
        {board.matchComplete && board.matchResult && (
          <div className="result-banner" role="status">
            🏆 Match Complete · {board.matchResult}
          </div>
        )}

        <div className="score-top">
          <div>
            <div className="eyebrow">
              {board.battingTeam} · Innings {board.innings}
              {board.inningsComplete ? ' (Completed)' : ' (Batting)'}
              {isOffline ? ' · Offline' : ''}
            </div>
            <div className="big">
              {board.runs}/{board.wickets} <span className="ov">({board.overs} ov)</span>
            </div>
          </div>
          <div className="rate-box">
            <div>
              <span className="m">CRR</span> <b>{board.runRate.toFixed(2)}</b>
            </div>
            {board.target !== null && (
              <div>
                <span className="m">Target</span> <b>{board.target}</b>
              </div>
            )}
            {board.requiredRate !== null && (
              <div>
                <span className="m">RRR</span> <b>{board.requiredRate.toFixed(2)}</b>
              </div>
            )}
          </div>
        </div>

        <div className="tw">
          <table>
            <caption className="sr-only">Batting scorecard</caption>
            <thead>
              <tr>
                <th scope="col">Batter</th>
                <th scope="col">R</th>
                <th scope="col">B</th>
                <th scope="col">4s</th>
                <th scope="col">6s</th>
                <th scope="col">SR</th>
              </tr>
            </thead>
            <tbody>
              {orderedBatters.length === 0 ? (
                <tr>
                  <td colSpan={6} className="m" style={{ textAlign: 'left' }}>
                    Waiting for first delivery…
                  </td>
                </tr>
              ) : (
                orderedBatters.map((bat) => (
                  <tr key={bat.name} className={!bat.out ? 'active-row' : ''}>
                    <td>
                      {bat.name}
                      {!bat.out ? (
                        ' *'
                      ) : (
                        <span className="m"> ({bat.dismissedBy ? `b ${bat.dismissedBy}` : 'out'})</span>
                      )}
                    </td>
                    <td><b>{bat.runs}</b></td>
                    <td>{bat.balls}</td>
                    <td>{bat.fours}</td>
                    <td>{bat.sixes}</td>
                    <td>{bat.strikeRate.toFixed(1)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>

          <div className="extras-row">
            <span>
              <b>Extras:</b> {board.extras}
              {ex ? ` (wd ${ex.wides}, nb ${ex.noBalls}, b ${ex.byes}, lb ${ex.legByes})` : ''}
            </span>
            <span>
              <b>Total:</b> {board.runs}/{board.wickets} ({board.overs} ov, RR {board.runRate.toFixed(2)})
            </span>
          </div>

          <table>
            <caption className="sr-only">Bowling scorecard</caption>
            <thead>
              <tr>
                <th scope="col">Bowler</th>
                <th scope="col">O</th>
                <th scope="col">M</th>
                <th scope="col">R</th>
                <th scope="col">W</th>
                <th scope="col">Econ</th>
              </tr>
            </thead>
            <tbody>
              {board.bowlers.map((bowl) => (
                <tr key={bowl.name}>
                  <td>{bowl.name}</td>
                  <td>{bowl.overs}</td>
                  <td>{bowl.maidens ?? 0}</td>
                  <td>{bowl.runs}</td>
                  <td><b>{bowl.wickets}</b></td>
                  <td>{bowl.economy.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        {board.fallOfWickets.length > 0 && (
          <div className="sub-panel">
            <h3>Fall of Wickets</h3>
            <p className="m" style={{ margin: 0 }}>
              {board.fallOfWickets
                .map((f) => `${f.score}-${f.wicket} (${f.batter}, ${f.over})`)
                .join(' · ')}
            </p>
          </div>
        )}

        {board.partnerships && board.partnerships.length > 0 && (
          <div className="sub-panel">
            <h3>Partnerships</h3>
            <ul className="compact-list">
              {board.partnerships.map((p) => (
                <li key={p.wicket} className="lb-row">
                  <span>
                    <b>Wkt {p.wicket}</b> · {p.batters} {p.active ? <span className="pill live">current</span> : null}
                  </span>
                  <span>
                    <b>{p.runs}</b> runs ({p.balls} balls)
                  </span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </section>

      <section aria-label="Innings summaries" className="ai">
        <h2>Innings AI Summaries</h2>
        {summaries.length === 0 ? (
          <p className="m">No completed innings yet. A 3-highlight AI summary is generated automatically when an innings concludes.</p>
        ) : (
          summaries.map((sum) => (
            <div key={sum.innings} className="summary-block">
              <div className="eyebrow">
                Innings {sum.innings} · {sum.score}
              </div>
              <ul className="compact-list">
                {sum.highlights.map((hl, i) => (
                  <li key={i}>• {hl}</li>
                ))}
              </ul>
            </div>
          ))
        )}
      </section>
    </>
  )
}

function ChaseSparkline({
  current,
  previous,
}: {
  current: Board['overSummary']
  previous?: Board['prevOverSummary']
}) {
  if (current.length < 2 && (!previous || previous.length < 2)) return null
  const width = 320
  const height = 48
  const maxOvers = Math.max(
    current[current.length - 1]?.over || 1,
    previous?.[previous.length - 1]?.over || 1,
    2
  )
  const maxRuns = Math.max(
    20,
    ...current.map((o) => o.cumRuns ?? 0),
    ...(previous || []).map((o) => o.cumRuns ?? 0)
  )
  const toPoints = (list: NonNullable<Board['prevOverSummary']>) => {
    const pts = list.map((o) => {
      const x = ((o.over / maxOvers) * (width - 12) + 6).toFixed(1)
      const y = (height - 6 - ((o.cumRuns ?? 0) / maxRuns) * (height - 12)).toFixed(1)
      return `${x},${y}`
    })
    return `6,${height - 6} ` + pts.join(' ')
  }

  return (
    <svg
      className="sparkline-svg"
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label="Cumulative run rate comparison sparkline"
    >
      {previous && previous.length > 0 && (
        <polyline
          fill="none"
          stroke="#6b7f99"
          strokeWidth="2"
          strokeDasharray="4 3"
          points={toPoints(previous)}
        />
      )}
      <polyline fill="none" stroke="#22e07a" strokeWidth="2.5" points={toPoints(current)} />
    </svg>
  )
}
