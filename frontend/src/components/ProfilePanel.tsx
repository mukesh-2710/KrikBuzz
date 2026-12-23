import { useCallback, useEffect, useState } from 'react'
import { api, ProfileData, User } from '../api'
import { AuthCard } from './AdminAuth'

export function ProfilePanel({
  user,
  onUser,
  fail,
}: {
  user: User | null
  onUser: (u: User) => void
  fail: (e: unknown) => void
}) {
  const [profile, setProfile] = useState<ProfileData | null>(null)
  const [loading, setLoading] = useState(false)

  const load = useCallback(() => {
    if (!user) {
      setProfile(null)
      return
    }
    setLoading(true)
    api<ProfileData>('/matches/demo/profile/me')
      .then(setProfile)
      .catch(fail)
      .finally(() => setLoading(false))
  }, [user, fail])

  useEffect(() => {
    load()
  }, [load])

  if (!user) {
    return <AuthCard onUser={onUser} fail={fail} />
  }

  if (loading && !profile) {
    return (
      <section aria-label="Fan profile loading">
        <div className="skel" aria-busy="true" />
      </section>
    )
  }

  return (
    <section aria-label="Fan Profile">
      <div className="section-head">
        <div>
          <h2 style={{ margin: 0 }}>{profile?.user.name ?? user.name}</h2>
          <span className="m">
            {profile?.user.email ?? user.email} · Role: <b>{profile?.user.role ?? user.role}</b>
          </span>
        </div>
        <button type="button" className="mini-btn" onClick={load}>
          Refresh
        </button>
      </div>

      {profile?.user.mutedUntil && (
        <div className="replay-banner">
          Chat muted until {new Date(profile.user.mutedUntil).toLocaleString()}
        </div>
      )}

      {profile && (
        <>
          <div className="health-grid">
            <div>
              <span className="m">Points Earned</span>
              <b>{profile.stats.totalPoints} pts</b>
            </div>
            <div>
              <span className="m">Leaderboard Rank</span>
              <b>{profile.stats.leaderboardRank ? `#${profile.stats.leaderboardRank}` : 'Unranked'}</b>
            </div>
            <div>
              <span className="m">Prediction Accuracy</span>
              <b>
                {profile.stats.accuracyPct}% ({profile.stats.exactHits}/{profile.stats.scoredPredictions} exact)
              </b>
            </div>
            <div>
              <span className="m">Chat Activity</span>
              <b>{profile.stats.chatCount} message(s)</b>
            </div>
          </div>

          <div className="sub-panel">
            <h3>Prediction History ({profile.predictions.length})</h3>
            {profile.predictions.length === 0 ? (
              <p className="m">No predictions submitted yet.</p>
            ) : (
              <ul className="compact-list">
                {profile.predictions.map((p) => (
                  <li key={`${p.innings}-${p.over}`} className="lb-row">
                    <span>
                      Innings {p.innings} · Over {p.over} · <b>{p.bucket}</b>
                    </span>
                    <span className="m">{p.points === null ? 'Pending' : `+${p.points} pts`}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="sub-panel">
            <h3>Recent Chat Activity</h3>
            {profile.recentChats.length === 0 ? (
              <p className="m">No chat messages sent yet.</p>
            ) : (
              <ul className="compact-list">
                {profile.recentChats.map((c) => (
                  <li key={c.id}>
                    <span>{c.text}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}
    </section>
  )
}
