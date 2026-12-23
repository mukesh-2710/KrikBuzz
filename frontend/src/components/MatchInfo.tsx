import { Board, MatchInfoData } from '../api'
import { ConnStatus } from '../useLiveMatch'

export function MatchInfo({
  info,
  board,
  connStatus,
}: {
  info: MatchInfoData | null
  board: Board | null
  connStatus: ConnStatus
}) {
  if (!info) {
    return (
      <section aria-label="Match info loading">
        <div className="skel" aria-busy="true" />
      </section>
    )
  }

  return (
    <section aria-label="Match Information">
      <div className="section-head">
        <h2>Match Info</h2>
        <span className={'pill ' + connStatus}>{info.status}</span>
      </div>

      <div className="health-grid">
        <div>
          <span className="m">Fixture</span>
          <b>{info.title}</b>
        </div>
        <div>
          <span className="m">Format</span>
          <b>{info.format ?? 'T20 (Simulated Demo)'}</b>
        </div>
        <div>
          <span className="m">Venue</span>
          <b>{info.venue ?? 'Simulated Match Centre'}</b>
        </div>
        <div>
          <span className="m">Current Innings / Seq</span>
          <b>
            Innings {board?.innings ?? info.innings} · Ball #{board?.lastSeq ?? info.seq}
          </b>
        </div>
      </div>

      {board?.matchComplete && board.matchResult && (
        <div className="result-banner" style={{ marginTop: 12 }}>
          🏆 {board.matchResult}
        </div>
      )}

      {info.rosters && (
        <div className="roster-grid">
          {Object.entries(info.rosters).map(([team, players]) => (
            <div key={team} className="sub-panel">
              <h3>{team} XI</h3>
              <p className="m" style={{ margin: 0 }}>
                {players.join(' · ')}
              </p>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
