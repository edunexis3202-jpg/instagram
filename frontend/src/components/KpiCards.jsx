import { Film, Heart, MessageCircle, Sparkles, Video } from 'lucide-react'

export default function KpiCards({ summary, stats, dailyCap }) {
  const repliesTotal = (summary?.text_replies_count ?? 0) + (summary?.reel_replies_count ?? 0)

  const cards = [
    {
      label: 'Reels Sent on Date',
      value: `${summary?.reels_sent_count ?? 0} / ${dailyCap ?? 25}`,
      icon: Film,
      color: 'var(--green)',
    },
    {
      label: 'Text + Reel Replies',
      value: repliesTotal,
      icon: MessageCircle,
      color: 'var(--accent)',
    },
    {
      label: 'Emoji Reactions',
      value: summary?.reactions_count ?? 0,
      icon: Heart,
      color: 'var(--pink)',
    },
    {
      label: 'Real Chat Pairs Learned',
      value: stats?.real_style_pairs ?? 0,
      icon: Sparkles,
      color: 'var(--amber)',
    },
    {
      label: 'Her Reels Analyzed',
      value: stats?.her_reels ?? 0,
      icon: Video,
      color: 'var(--accent)',
    },
  ]

  return (
    <div className="cards">
      {cards.map((c) => {
        const Icon = c.icon
        return (
          <div className="card" key={c.label}>
            <div className="card-head">
              <span className="lbl">{c.label}</span>
              <Icon size={16} color={c.color} />
            </div>
            <div className="num" style={{ color: c.color }}>
              {c.value}
            </div>
          </div>
        )
      })}
    </div>
  )
}
