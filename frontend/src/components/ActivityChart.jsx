export default function ActivityChart({ stats, multiDay }) {
  const herN = stats?.her_messages ?? 0
  const myN = stats?.my_messages ?? 0
  const reelN = stats?.her_reels ?? 0
  const total = Math.max(1, herN + myN + reelN)

  const days = multiDay || []
  const maxTotal = Math.max(
    1,
    ...days.map((d) => d.reels_sent + d.text_replies + d.reel_replies + d.reactions),
  )

  return (
    <div className="panel">
      <h2>Chat Dataset &amp; 7-Day Activity</h2>

      <div className="lbl">Complete History Breakdown</div>
      <div className="split-bar">
        <div className="bar-her" style={{ width: `${((herN / total) * 100).toFixed(1)}%` }} />
        <div className="bar-me" style={{ width: `${((myN / total) * 100).toFixed(1)}%` }} />
        <div className="bar-reels" style={{ width: `${((reelN / total) * 100).toFixed(1)}%` }} />
      </div>
      <div className="legend">
        <span>
          <span className="dot" style={{ background: 'var(--pink)' }} />
          Her Texts ({herN})
        </span>
        <span>
          <span className="dot" style={{ background: 'var(--accent)' }} />
          Your Texts ({myN})
        </span>
        <span>
          <span className="dot" style={{ background: 'var(--green)' }} />
          Her Reels ({reelN})
        </span>
      </div>

      <div className="lbl" style={{ marginTop: 18 }}>
        Recent Daily Activity (Reels / Replies / Reactions)
      </div>
      <div className="chart-rows">
        {days.length === 0 ? (
          <div className="empty">No multi-day logs yet.</div>
        ) : (
          days.map((d) => {
            const replies = d.text_replies + d.reel_replies
            return (
              <div className="chart-row" key={d.local_date}>
                <div>{d.local_date}</div>
                <div className="chart-track">
                  <div
                    className="seg-reel"
                    style={{ width: `${((d.reels_sent / maxTotal) * 100).toFixed(1)}%` }}
                    title={`Reels: ${d.reels_sent}`}
                  />
                  <div
                    className="seg-text"
                    style={{ width: `${((replies / maxTotal) * 100).toFixed(1)}%` }}
                    title={`Replies: ${replies}`}
                  />
                  <div
                    className="seg-react"
                    style={{ width: `${((d.reactions / maxTotal) * 100).toFixed(1)}%` }}
                    title={`Reactions: ${d.reactions}`}
                  />
                </div>
                <div style={{ textAlign: 'right', color: 'var(--muted)' }}>
                  {d.reels_sent}r / {replies}m
                </div>
              </div>
            )
          })
        )}
      </div>
    </div>
  )
}
