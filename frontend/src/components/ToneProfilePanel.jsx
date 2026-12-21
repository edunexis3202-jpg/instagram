import { RefreshCw } from 'lucide-react'

export default function ToneProfilePanel({ profile, onReanalyze, reanalyzing }) {
  const p = profile || {}

  return (
    <div className="panel">
      <h2>
        <span>Her Tone &amp; Personality Profile</span>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <span className="badge">
            {p.dominant_tone || 'unknown'} • {p.language_style || 'hinglish'}
          </span>
          <button onClick={onReanalyze} disabled={reanalyzing} title="Re-analyze stored chats &amp; reels">
            <RefreshCw size={14} />
            {reanalyzing ? 'Analyzing...' : 'Re-Analyze'}
          </button>
        </div>
      </h2>

      <div className="chips">
        {(p.top_emojis || []).map((emoji, idx) => (
          <span className="chip" key={`${emoji}-${idx}`}>
            {emoji}
          </span>
        ))}
      </div>

      <div className="lbl" style={{ marginTop: 10 }}>
        Interests &amp; Vibes
      </div>
      <div className="chips">
        {(p.interests || []).map((item) => (
          <span className="chip" key={item}>
            {item}
          </span>
        ))}
      </div>

      <div className="lbl" style={{ marginTop: 10 }}>
        Recommended Reel Hashtags
      </div>
      <div className="chips">
        {(p.recommended_hashtags || []).map((tag) => (
          <span className="chip" key={tag}>
            #{tag}
          </span>
        ))}
      </div>

      <div className="summary-box">
        <strong>Chat Summary:</strong>{' '}
        {p.chat_summary || 'Run --analyze-full to synthesize her complete chat summary.'}
      </div>
      <div className="summary-box" style={{ borderLeftColor: 'var(--accent)' }}>
        <strong>Reply Strategy:</strong>{' '}
        {p.reply_guidance || 'Match her casual Hinglish banter using tum.'}
      </div>
    </div>
  )
}
