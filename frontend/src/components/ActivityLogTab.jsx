import { useMemo, useState } from 'react'

const FILTERS = [
  { id: 'all', label: 'All' },
  { id: 'text_reply', label: 'Text Replies' },
  { id: 'reel_reply', label: 'Reel Replies' },
  { id: 'reel_react', label: 'Reactions' },
  { id: 'reel_sent', label: 'Reels Sent' },
]

export default function ActivityLogTab({ entries }) {
  const [filter, setFilter] = useState('all')
  const [search, setSearch] = useState('')

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    return (entries || [])
      .filter((e) => {
        if (filter !== 'all') {
          if (filter === 'reel_react') {
            if (!['reel_react', 'fallback_react'].includes(e.event_type)) return false
          } else if (e.event_type !== filter) {
            return false
          }
        }
        if (q) {
          const hay = `${e.her_input} ${e.bot_output} ${e.event_type}`.toLowerCase()
          if (!hay.includes(q)) return false
        }
        return true
      })
      .slice()
      .reverse()
  }, [entries, filter, search])

  return (
    <div>
      <div className="filters">
        {FILTERS.map((f) => (
          <button
            key={f.id}
            className={`pill ${filter === f.id ? 'active' : ''}`}
            onClick={() => setFilter(f.id)}
          >
            {f.label}
          </button>
        ))}
        <input
          type="search"
          placeholder="Search replies or captions..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{ marginLeft: 'auto', minWidth: 220 }}
        />
      </div>

      <table>
        <thead>
          <tr>
            <th>Time (UTC)</th>
            <th>Type</th>
            <th>Her Input / Topic</th>
            <th>Bot Reply / Reel</th>
          </tr>
        </thead>
        <tbody>
          {filtered.length === 0 ? (
            <tr>
              <td colSpan="4" className="empty">
                No matching activity on this date yet.
              </td>
            </tr>
          ) : (
            filtered.map((e, idx) => (
              <tr key={`${e.created_at}-${idx}`}>
                <td>{(e.created_at || '').slice(0, 19).replace('T', ' ')}</td>
                <td>
                  <code>{e.event_type}</code>
                </td>
                <td>{e.her_input}</td>
                <td>{e.bot_output}</td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  )
}
