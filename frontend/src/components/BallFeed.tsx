import { Ball } from '../api'

export function BallFeed({ balls }: { balls: Ball[] }) {
  return (
    <section aria-label="Ball-by-ball commentary">
      <div className="section-head">
        <h2>Ball-by-Ball</h2>
        <span className="m">{balls.length ? `Latest #${balls[0].seq}` : 'Live stream'}</span>
      </div>
      {balls.length === 0 ? (
        <p className="m">Waiting for the first ball from the simulator…</p>
      ) : (
        <ul className="feed-list" aria-live="polite">
          {balls.map((b) => {
            const badge = b.wicket
              ? 'W'
              : b.kind === 'wd'
                ? 'wd'
                : b.kind === 'nb'
                  ? 'nb'
                  : b.total
            const cls =
              'bd ' +
              (b.wicket ? 'w' : b.total >= 6 ? 's6' : b.total >= 4 ? 'f' : b.kind === 'wd' || b.kind === 'nb' ? 'ex' : '')
            return (
              <li key={b.seq} className={b.wicket ? 'ball-wicket-row' : ''}>
                <div className="ball-row-top">
                  <span className="over-tag">
                    Inn {b.innings} · {b.over - 1}.{b.ball}
                  </span>
                  <span className={cls}>{badge}</span>
                  <span className="ball-matchup">
                    {b.bowler} to {b.batter}
                  </span>
                  <span className="m seq-tag">#{b.seq}</span>
                </div>
                <div className="ball-comm">
                  {b.commentary ?? `${b.bowler} to ${b.batter}, ${b.total} run(s).`}
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
