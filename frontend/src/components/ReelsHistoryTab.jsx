export default function ReelsHistoryTab({ sentReels, herReels }) {
  return (
    <div className="grid-2" style={{ marginBottom: 0 }}>
      <div>
        <h2 style={{ fontSize: '0.95rem' }}>Reels Bot Sent Her ({sentReels.length})</h2>
        <table>
          <thead>
            <tr>
              <th>Reel</th>
              <th>Hashtag</th>
              <th>Sent At</th>
            </tr>
          </thead>
          <tbody>
            {sentReels.length === 0 ? (
              <tr>
                <td colSpan="3" className="empty">
                  No reels sent yet.
                </td>
              </tr>
            ) : (
              sentReels.map((r, idx) => (
                <tr key={`${r.media_id}-${idx}`}>
                  <td>
                    <a
                      href={`https://www.instagram.com/reel/${r.code}/`}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {r.code || r.media_id}
                    </a>
                  </td>
                  <td>#{r.hashtag || 'reel'}</td>
                  <td>{(r.sent_at || '').slice(0, 19).replace('T', ' ')}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <div>
        <h2 style={{ fontSize: '0.95rem' }}>Recent Reels She Sent You ({herReels.length})</h2>
        <table>
          <thead>
            <tr>
              <th>Reel</th>
              <th>Caption / Context</th>
              <th>Source</th>
            </tr>
          </thead>
          <tbody>
            {herReels.length === 0 ? (
              <tr>
                <td colSpan="3" className="empty">
                  No incoming reels recorded yet.
                </td>
              </tr>
            ) : (
              herReels.map((r, idx) => (
                <tr key={`${r.reel_code}-${idx}`}>
                  <td>
                    {r.reel_code ? (
                      <a
                        href={`https://www.instagram.com/reel/${r.reel_code}/`}
                        target="_blank"
                        rel="noreferrer"
                      >
                        {r.reel_code}
                      </a>
                    ) : (
                      '-'
                    )}
                  </td>
                  <td>{r.caption}</td>
                  <td>
                    <code>{r.source}</code>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
