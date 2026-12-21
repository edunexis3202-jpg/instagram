import { useCallback, useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import ActivityChart from './components/ActivityChart.jsx'
import ActivityLogTab from './components/ActivityLogTab.jsx'
import ChatExplorerTab from './components/ChatExplorerTab.jsx'
import KpiCards from './components/KpiCards.jsx'
import ReelsHistoryTab from './components/ReelsHistoryTab.jsx'
import ToneProfilePanel from './components/ToneProfilePanel.jsx'

export default function App() {
  const [date, setDate] = useState(() => new Date().toISOString().slice(0, 10))
  const [autoRefresh, setAutoRefresh] = useState(true)
  const [activeTab, setActiveTab] = useState('activity')
  const [analytics, setAnalytics] = useState(null)
  const [pairs, setPairs] = useState([])
  const [pairQuery, setPairQuery] = useState('')
  const [reelsData, setReelsData] = useState({ sent_reels: [], her_reels: [] })
  const [reanalyzing, setReanalyzing] = useState(false)

  const loadAnalytics = useCallback(async () => {
    const res = await fetch(`/api/analytics?date=${encodeURIComponent(date)}`)
    const data = await res.json()
    setAnalytics(data)
  }, [date])

  const loadPairs = useCallback(async (queryText) => {
    const res = await fetch(`/api/pairs?q=${encodeURIComponent(queryText)}`)
    const data = await res.json()
    setPairs(data.pairs || [])
  }, [])

  const loadReels = useCallback(async () => {
    const res = await fetch('/api/reels')
    const data = await res.json()
    setReelsData(data)
  }, [])

  const loadAll = useCallback(async () => {
    await loadAnalytics()
    if (activeTab === 'pairs') await loadPairs(pairQuery)
    if (activeTab === 'reels') await loadReels()
  }, [activeTab, loadAnalytics, loadPairs, loadReels, pairQuery])

  useEffect(() => {
    loadAll()
  }, [loadAll])

  useEffect(() => {
    if (!autoRefresh) return undefined
    const id = setInterval(loadAll, 15000)
    return () => clearInterval(id)
  }, [autoRefresh, loadAll])

  const handleReanalyze = async () => {
    setReanalyzing(true)
    try {
      await fetch('/api/reanalyze', { method: 'POST' })
      await loadAnalytics()
    } finally {
      setReanalyzing(false)
    }
  }

  return (
    <div className="wrap">
      <div className="topbar">
        <div>
          <div className="title-row">
            <h1>InstaWingman AI</h1>
            <span className="badge pink">@{analytics?.target || 'bestie'}</span>
          </div>
          <div className="sub">React Analytics, Tone Intelligence &amp; Daily Monitor</div>
        </div>
        <div className="controls">
          <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          <label className="badge green" style={{ cursor: 'pointer' }}>
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
            />
            Live Refresh (15s)
          </label>
          <button className="primary" onClick={loadAll}>
            <RefreshCw size={14} />
            Refresh
          </button>
        </div>
      </div>

      <KpiCards
        summary={analytics?.summary}
        stats={analytics?.stats}
        dailyCap={analytics?.daily_cap}
      />

      <div className="grid-2">
        <ToneProfilePanel
          profile={analytics?.profile}
          onReanalyze={handleReanalyze}
          reanalyzing={reanalyzing}
        />
        <ActivityChart stats={analytics?.stats} multiDay={analytics?.multi_day} />
      </div>

      <div className="panel">
        <div className="tabs">
          <button
            className={`tab-btn ${activeTab === 'activity' ? 'active' : ''}`}
            onClick={() => setActiveTab('activity')}
          >
            Daily Replies &amp; Reels Log
          </button>
          <button
            className={`tab-btn ${activeTab === 'pairs' ? 'active' : ''}`}
            onClick={() => {
              setActiveTab('pairs')
              loadPairs(pairQuery)
            }}
          >
            Real Chat History Explorer
          </button>
          <button
            className={`tab-btn ${activeTab === 'reels' ? 'active' : ''}`}
            onClick={() => {
              setActiveTab('reels')
              loadReels()
            }}
          >
            Reels History (Sent &amp; Received)
          </button>
        </div>

        {activeTab === 'activity' && (
          <ActivityLogTab entries={analytics?.summary?.entries || []} />
        )}
        {activeTab === 'pairs' && (
          <ChatExplorerTab
            pairs={pairs}
            query={pairQuery}
            onQueryChange={(val) => {
              setPairQuery(val)
              loadPairs(val)
            }}
          />
        )}
        {activeTab === 'reels' && (
          <ReelsHistoryTab
            sentReels={reelsData.sent_reels || []}
            herReels={reelsData.her_reels || []}
          />
        )}
      </div>
    </div>
  )
}
