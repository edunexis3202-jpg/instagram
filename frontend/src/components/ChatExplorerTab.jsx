export default function ChatExplorerTab({ pairs, query, onQueryChange }) {
  return (
    <div>
      <div className="filters">
        <input
          type="search"
          placeholder="Search past chats (e.g. hoodie, babuu, Virat)..."
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
          style={{ minWidth: 300 }}
        />
      </div>

      <table>
        <thead>
          <tr>
            <th>Her Message</th>
            <th>Your Real Reply</th>
            <th>Source</th>
          </tr>
        </thead>
        <tbody>
          {pairs.length === 0 ? (
            <tr>
              <td colSpan="3" className="empty">
                No matching chat pairs found.
              </td>
            </tr>
          ) : (
            pairs.map((p, idx) => (
              <tr key={idx}>
                <td>{p.her_text}</td>
                <td>{p.my_reply}</td>
                <td>
                  <code>{p.source}</code>
                </td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  )
}
