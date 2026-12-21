"""Interactive frontend analytics & monitoring dashboard for InstaWingman AI."""

from __future__ import annotations

import hmac
import json
import logging
import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from instawingman.agents.analyzer_agent import HerAnalyzerAgent
from instawingman.config import Settings
from instawingman.storage import WingmanDB

logger = logging.getLogger(__name__)
FRONTEND_DIST_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"

_DASHBOARD_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>InstaWingman AI — Analytics & Live Monitor</title>
  <style>
    :root {
      --bg: #090d16;
      --panel: #111827;
      --panel-2: #1a2234;
      --border: #253047;
      --text: #e2e8f0;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --pink: #f472b6;
      --green: #34d399;
      --amber: #fbbf24;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      padding: 24px;
      font-family: Inter, system-ui, -apple-system, sans-serif;
      background: radial-gradient(circle at top right, #162038, var(--bg) 55%);
      color: var(--text);
      min-height: 100vh;
    }
    .wrap { max-width: 1180px; margin: 0 auto; }
    .topbar {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 12px; margin-bottom: 20px;
    }
    h1 { margin: 0; font-size: 1.55rem; letter-spacing: -0.02em; }
    .sub { color: var(--muted); font-size: 0.9rem; margin-top: 4px; }
    .controls { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
    input[type="date"], input[type="search"], button {
      background: var(--panel); color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 8px 12px; font-size: 0.88rem;
    }
    button { cursor: pointer; font-weight: 600; transition: 0.15s; }
    button:hover { border-color: var(--accent); color: var(--accent); }
    button.primary { background: #0284c7; border-color: #0284c7; color: #fff; }
    button.primary:hover { background: #0369a1; color: #fff; }
    .badge {
      display: inline-flex; align-items: center; gap: 6px;
      padding: 4px 10px; border-radius: 999px; font-size: 0.78rem; font-weight: 600;
      background: rgba(56, 189, 248, 0.12); color: var(--accent); border: 1px solid rgba(56, 189, 248, 0.25);
    }
    .badge.pink { background: rgba(244, 114, 182, 0.12); color: var(--pink); border-color: rgba(244, 114, 182, 0.25); }
    .badge.green { background: rgba(52, 211, 153, 0.12); color: var(--green); border-color: rgba(52, 211, 153, 0.25); }
    .cards {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
      gap: 12px; margin-bottom: 20px;
    }
    .card {
      background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 15px 17px;
    }
    .num { font-size: 1.75rem; font-weight: 700; color: var(--accent); margin-bottom: 4px; }
    .lbl { color: var(--muted); font-size: 0.83rem; }
    .grid-2 {
      display: grid; grid-template-columns: 1.2fr 1fr; gap: 16px; margin-bottom: 20px;
    }
    @media (max-width: 900px) { .grid-2 { grid-template-columns: 1fr; } }
    .panel {
      background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 18px;
    }
    .panel h2 { margin: 0 0 12px; font-size: 1.05rem; display: flex; justify-content: space-between; align-items: center; }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0; }
    .chip {
      background: var(--panel-2); border: 1px solid var(--border); border-radius: 999px;
      padding: 4px 10px; font-size: 0.8rem; color: #cbd5e1;
    }
    .summary-box {
      background: var(--panel-2); border-left: 3px solid var(--pink);
      padding: 10px 12px; border-radius: 6px; font-size: 0.88rem; line-height: 1.5; margin-top: 10px;
    }
    .split-bar {
      height: 12px; border-radius: 999px; overflow: hidden; display: flex; background: var(--panel-2); margin: 10px 0;
    }
    .bar-her { background: var(--pink); }
    .bar-me { background: var(--accent); }
    .bar-reels { background: var(--green); }
    .legend { display: flex; flex-wrap: wrap; gap: 14px; font-size: 0.82rem; color: var(--muted); }
    .dot { width: 10px; height: 10px; border-radius: 50%; display: inline-block; margin-right: 5px; }
    .chart-rows { display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }
    .chart-row { display: grid; grid-template-columns: 92px 1fr 75px; gap: 10px; align-items: center; font-size: 0.82rem; }
    .chart-track { background: var(--panel-2); border-radius: 6px; height: 16px; display: flex; overflow: hidden; }
    .seg-reel { background: var(--green); }
    .seg-text { background: var(--accent); }
    .seg-react { background: var(--amber); }
    .tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; }
    .tab-btn.active { background: var(--accent); color: #090d16; border-color: var(--accent); }
    .filters { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; align-items: center; }
    .pill {
      background: var(--panel-2); border: 1px solid var(--border); color: var(--muted);
      border-radius: 999px; padding: 5px 11px; font-size: 0.8rem; cursor: pointer;
    }
    .pill.active { border-color: var(--pink); color: var(--pink); background: rgba(244, 114, 182, 0.1); }
    table { width: 100%; border-collapse: collapse; }
    th, td {
      text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--border);
      font-size: 0.87rem; vertical-align: top;
    }
    th { color: var(--muted); font-weight: 600; font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.03em; }
    code { background: var(--panel-2); padding: 2px 6px; border-radius: 4px; color: var(--pink); font-size: 0.8rem; }
    a { color: var(--accent); text-decoration: none; }
    a:hover { text-decoration: underline; }
    .empty { color: var(--muted); text-align: center; padding: 24px; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="topbar">
      <div>
        <h1>InstaWingman AI <span class="badge pink" id="target-badge">@...</span></h1>
        <div class="sub">Complete Chat, Tone &amp; Reel Analytics Dashboard</div>
      </div>
      <div class="controls">
        <input type="date" id="date-picker" />
        <label class="badge green"><input type="checkbox" id="auto-refresh" checked /> Live Refresh (15s)</label>
        <button class="primary" onclick="loadAll()">Refresh Now</button>
      </div>
    </div>

    <div class="cards">
      <div class="card"><div class="num" id="kpi-reels">0 / 25</div><div class="lbl">Reels Sent on Selected Date</div></div>
      <div class="card"><div class="num" id="kpi-replies">0</div><div class="lbl">Text + Reel Replies</div></div>
      <div class="card"><div class="num" id="kpi-reacts">0</div><div class="lbl">Emoji Reactions</div></div>
      <div class="card"><div class="num" id="kpi-pairs">0</div><div class="lbl">Real Chat Pairs Learned</div></div>
      <div class="card"><div class="num" id="kpi-her-reels">0</div><div class="lbl">Reels She Sent (Analyzed)</div></div>
    </div>

    <div class="grid-2">
      <div class="panel">
        <h2>
          <span>Her Tone &amp; Personality Profile</span>
          <span class="badge" id="profile-tone">loading...</span>
        </h2>
        <div class="chips" id="profile-emojis"></div>
        <div style="font-size:0.82rem;color:var(--muted);margin-top:8px;">Interests &amp; Vibes</div>
        <div class="chips" id="profile-interests"></div>
        <div style="font-size:0.82rem;color:var(--muted);margin-top:8px;">Recommended Reel Hashtags</div>
        <div class="chips" id="profile-hashtags"></div>
        <div class="summary-box" id="profile-summary">Loading chat summary...</div>
        <div class="summary-box" style="border-left-color:var(--accent);" id="profile-guidance">Loading reply guidance...</div>
      </div>

      <div class="panel">
        <h2>Chat Dataset &amp; 7-Day Activity</h2>
        <div style="font-size:0.82rem;color:var(--muted);">Complete History Breakdown</div>
        <div class="split-bar" id="history-bar"></div>
        <div class="legend" id="history-legend"></div>
        <div style="font-size:0.82rem;color:var(--muted);margin-top:16px;">Recent Daily Activity (Reels / Replies / Reactions)</div>
        <div class="chart-rows" id="daily-chart"></div>
      </div>
    </div>

    <div class="panel">
      <div class="tabs">
        <button class="tab-btn active" onclick="switchTab('activity', this)">Daily Replies &amp; Reels Log</button>
        <button class="tab-btn" onclick="switchTab('pairs', this)">Real Chat History Explorer</button>
        <button class="tab-btn" onclick="switchTab('reels', this)">Reels History (Sent &amp; Received)</button>
      </div>

      <div id="tab-activity">
        <div class="filters">
          <button class="pill active" onclick="setFilter('all', this)">All</button>
          <button class="pill" onclick="setFilter('text_reply', this)">Text Replies</button>
          <button class="pill" onclick="setFilter('reel_reply', this)">Reel Replies</button>
          <button class="pill" onclick="setFilter('reel_react', this)">Reactions</button>
          <button class="pill" onclick="setFilter('reel_sent', this)">Reels Sent</button>
          <input type="search" id="activity-search" placeholder="Search replies or captions..." oninput="renderActivity()" style="margin-left:auto;min-width:220px;" />
        </div>
        <table>
          <thead><tr><th>Time (UTC)</th><th>Type</th><th>Her Input / Topic</th><th>Bot Reply / Reel</th></tr></thead>
          <tbody id="activity-body"></tbody>
        </table>
      </div>

      <div id="tab-pairs" style="display:none;">
        <div class="filters">
          <input type="search" id="pairs-search" placeholder="Search past chats (e.g. hoodie, babuu, exam)..." oninput="loadPairs()" style="min-width:280px;" />
        </div>
        <table>
          <thead><tr><th>Her Message</th><th>Your Real Reply</th><th>Source</th></tr></thead>
          <tbody id="pairs-body"></tbody>
        </table>
      </div>

      <div id="tab-reels" style="display:none;">
        <div class="grid-2" style="margin-bottom:0;">
          <div>
            <h2 style="font-size:0.95rem;">Reels Bot Sent Her</h2>
            <table>
              <thead><tr><th>Reel</th><th>Hashtag</th><th>Sent At</th></tr></thead>
              <tbody id="sent-reels-body"></tbody>
            </table>
          </div>
          <div>
            <h2 style="font-size:0.95rem;">Recent Reels She Sent You</h2>
            <table>
              <thead><tr><th>Reel</th><th>Caption / Context</th><th>Source</th></tr></thead>
              <tbody id="her-reels-body"></tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  </div>

  <script>
    let currentFilter = 'all';
    let currentEntries = [];
    const datePicker = document.getElementById('date-picker');
    datePicker.value = new Date().toISOString().slice(0, 10);
    datePicker.addEventListener('change', loadAll);

    function esc(s) {
      return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    }

    function switchTab(name, btn) {
      ['activity', 'pairs', 'reels'].forEach(t => {
        document.getElementById('tab-' + t).style.display = (t === name) ? '' : 'none';
      });
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      if (name === 'pairs') loadPairs();
      if (name === 'reels') loadReels();
    }

    function setFilter(f, btn) {
      currentFilter = f;
      document.querySelectorAll('.pill').forEach(p => p.classList.remove('active'));
      btn.classList.add('active');
      renderActivity();
    }

    function renderActivity() {
      const q = document.getElementById('activity-search').value.trim().toLowerCase();
      const filtered = currentEntries.filter(e => {
        if (currentFilter !== 'all') {
          if (currentFilter === 'reel_react' && !['reel_react', 'fallback_react'].includes(e.event_type)) return false;
          else if (currentFilter !== 'reel_react' && e.event_type !== currentFilter) return false;
        }
        if (q) {
          const hay = (e.her_input + ' ' + e.bot_output + ' ' + e.event_type).toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      }).slice().reverse();

      const tbody = document.getElementById('activity-body');
      tbody.innerHTML = filtered.length ? filtered.map(e => `
        <tr>
          <td>${esc((e.created_at || '').slice(0, 19).replace('T', ' '))}</td>
          <td><code>${esc(e.event_type)}</code></td>
          <td>${esc(e.her_input)}</td>
          <td>${esc(e.bot_output)}</td>
        </tr>
      `).join('') : '<tr><td colspan="4" class="empty">No matching activity on this date yet.</td></tr>';
    }

    async function loadAnalytics() {
      const res = await fetch('/api/analytics?date=' + encodeURIComponent(datePicker.value));
      const data = await res.json();

      document.getElementById('target-badge').textContent = '@' + (data.target || 'bestie');
      document.getElementById('kpi-reels').textContent = `${data.summary.reels_sent_count} / ${data.daily_cap}`;
      document.getElementById('kpi-replies').textContent = (data.summary.text_replies_count + data.summary.reel_replies_count);
      document.getElementById('kpi-reacts').textContent = data.summary.reactions_count;
      document.getElementById('kpi-pairs').textContent = data.stats.real_style_pairs;
      document.getElementById('kpi-her-reels').textContent = data.stats.her_reels;

      const p = data.profile || {};
      document.getElementById('profile-tone').textContent = `${p.dominant_tone || 'unknown'} • ${p.language_style || 'hinglish'}`;
      document.getElementById('profile-emojis').innerHTML = (p.top_emojis || []).map(e => `<span class="chip">${esc(e)}</span>`).join('');
      document.getElementById('profile-interests').innerHTML = (p.interests || []).map(i => `<span class="chip">${esc(i)}</span>`).join('');
      document.getElementById('profile-hashtags').innerHTML = (p.recommended_hashtags || []).map(h => `<span class="chip">#${esc(h)}</span>`).join('');
      document.getElementById('profile-summary').innerHTML = `<strong>Chat Summary:</strong> ${esc(p.chat_summary || 'Run --analyze-full to build summary.')}`;
      document.getElementById('profile-guidance').innerHTML = `<strong>Reply Strategy:</strong> ${esc(p.reply_guidance || 'Match her casual Hinglish vibe.')}`;

      const herN = data.stats.her_messages || 0;
      const myN = data.stats.my_messages || 0;
      const reelN = data.stats.her_reels || 0;
      const total = Math.max(1, herN + myN + reelN);
      document.getElementById('history-bar').innerHTML = `
        <div class="bar-her" style="width:${(herN/total*100).toFixed(1)}%"></div>
        <div class="bar-me" style="width:${(myN/total*100).toFixed(1)}%"></div>
        <div class="bar-reels" style="width:${(reelN/total*100).toFixed(1)}%"></div>
      `;
      document.getElementById('history-legend').innerHTML = `
        <span><span class="dot" style="background:var(--pink)"></span>Her Texts (${herN})</span>
        <span><span class="dot" style="background:var(--accent)"></span>Your Texts (${myN})</span>
        <span><span class="dot" style="background:var(--green)"></span>Her Reels (${reelN})</span>
      `;

      const days = data.multi_day || [];
      const maxTotal = Math.max(1, ...days.map(d => d.reels_sent + d.text_replies + d.reel_replies + d.reactions));
      document.getElementById('daily-chart').innerHTML = days.length ? days.map(d => {
        const replies = d.text_replies + d.reel_replies;
        const tot = d.reels_sent + replies + d.reactions;
        return `
          <div class="chart-row">
            <div>${esc(d.local_date)}</div>
            <div class="chart-track">
              <div class="seg-reel" style="width:${(d.reels_sent/maxTotal*100).toFixed(1)}%" title="Reels: ${d.reels_sent}"></div>
              <div class="seg-text" style="width:${(replies/maxTotal*100).toFixed(1)}%" title="Replies: ${replies}"></div>
              <div class="seg-react" style="width:${(d.reactions/maxTotal*100).toFixed(1)}%" title="Reactions: ${d.reactions}"></div>
            </div>
            <div style="text-align:right;color:var(--muted)">${d.reels_sent}r / ${replies}m</div>
          </div>
        `;
      }).join('') : '<div class="empty">No multi-day logs yet.</div>';

      currentEntries = data.summary.entries || [];
      renderActivity();
    }

    async function loadPairs() {
      const q = document.getElementById('pairs-search').value.trim();
      const res = await fetch('/api/pairs?q=' + encodeURIComponent(q));
      const data = await res.json();
      document.getElementById('pairs-body').innerHTML = data.pairs.length ? data.pairs.map(p => `
        <tr><td>${esc(p.her_text)}</td><td>${esc(p.my_reply)}</td><td><code>${esc(p.source)}</code></td></tr>
      `).join('') : '<tr><td colspan="3" class="empty">No chat pairs found.</td></tr>';
    }

    async function loadReels() {
      const res = await fetch('/api/reels');
      const data = await res.json();
      document.getElementById('sent-reels-body').innerHTML = data.sent_reels.length ? data.sent_reels.map(r => `
        <tr>
          <td><a href="https://www.instagram.com/reel/${esc(r.code)}/" target="_blank">${esc(r.code || r.media_id)}</a></td>
          <td>#${esc(r.hashtag || 'reel')}</td>
          <td>${esc((r.sent_at || '').slice(0, 19).replace('T', ' '))}</td>
        </tr>
      `).join('') : '<tr><td colspan="3" class="empty">No reels sent yet.</td></tr>';

      document.getElementById('her-reels-body').innerHTML = data.her_reels.length ? data.her_reels.map(r => `
        <tr>
          <td>${r.reel_code ? `<a href="https://www.instagram.com/reel/${esc(r.reel_code)}/" target="_blank">${esc(r.reel_code)}</a>` : '-'}</td>
          <td>${esc(r.caption)}</td>
          <td><code>${esc(r.source)}</code></td>
        </tr>
      `).join('') : '<tr><td colspan="3" class="empty">No incoming reels recorded yet.</td></tr>';
    }

    async function loadAll() {
      await loadAnalytics();
      if (document.getElementById('tab-pairs').style.display !== 'none') await loadPairs();
      if (document.getElementById('tab-reels').style.display !== 'none') await loadReels();
    }

    loadAll();
    setInterval(() => {
      if (document.getElementById('auto-refresh').checked) loadAll();
    }, 15000);
  </script>
</body>
</html>
"""


def render_dashboard_html(
    summary: dict[str, Any] | None = None,
    target_username: str = "",
    daily_cap: int = 25,
    tone: str = "",
) -> str:
    """Return the interactive single-page analytics dashboard HTML."""
    del summary, target_username, daily_cap, tone  # Live data loads via /api/analytics
    return _DASHBOARD_TEMPLATE


def start_dashboard_server(
    db_path: str,
    target_username: str,
    daily_cap: int,
    port: int = 8080,
    sync_token: str = "",
) -> ThreadingHTTPServer | None:
    """Start a background HTTP analytics & status dashboard server if `port > 0`."""
    if port <= 0:
        return None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, payload: Any, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Sync-Token, Authorization")
            self.end_headers()

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/restore":
                expected = sync_token or Settings.from_env().compute_sync_token()
                if not expected:
                    self._send_json({"error": "Sync token not configured on server"}, status=403)
                    return
                provided = (self.headers.get("X-Sync-Token") or "").strip()
                if not provided:
                    auth_hdr = (self.headers.get("Authorization") or "").strip()
                    if auth_hdr.lower().startswith("bearer "):
                        provided = auth_hdr[7:].strip()
                if not hmac.compare_digest(provided, expected):
                    self._send_json({"error": "Unauthorized"}, status=401)
                    return

                try:
                    content_len = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    self._send_json({"error": "Invalid Content-Length"}, status=400)
                    return
                if content_len <= 0 or content_len > 25 * 1024 * 1024:
                    self._send_json({"error": "Invalid payload size"}, status=400)
                    return
                try:
                    payload = json.loads(self.rfile.read(content_len).decode("utf-8"))
                except Exception as exc:
                    self._send_json({"error": f"Invalid JSON payload: {exc}"}, status=400)
                    return
                if not isinstance(payload, dict):
                    self._send_json({"error": "Expected JSON object snapshot"}, status=400)
                    return
                with WingmanDB(db_path) as db:
                    restored = db.import_snapshot(payload)
                    self._send_json({"restored": restored, "stats": db.get_stats()})
                return

            if parsed.path != "/api/reanalyze":
                self._send_json({"error": "Not found"}, status=404)
                return
            settings = Settings.from_env()
            gemini = None
            if settings.gemini_api_key:
                try:
                    from google import genai

                    gemini = genai.Client(api_key=settings.gemini_api_key)
                except Exception:
                    gemini = None
            with WingmanDB(db_path) as db:
                analyzer = HerAnalyzerAgent(
                    gemini_client=gemini,
                    model=settings.gemini_model,
                )
                profile = analyzer.analyze(
                    db,
                    settings.interest_hashtags,
                    use_llm=gemini is not None,
                )
                self._send_json({"profile": json.loads(profile.to_json())})

        def _serve_dist_file(self, rel_path: str) -> bool:
            if not FRONTEND_DIST_DIR.is_dir():
                return False
            clean_rel = rel_path.lstrip("/") or "index.html"
            candidate = (FRONTEND_DIST_DIR / clean_rel).resolve()
            dist_root = FRONTEND_DIST_DIR.resolve()
            if dist_root not in candidate.parents and candidate != dist_root:
                return False
            if not candidate.is_file():
                candidate = dist_root / "index.html"
                if not candidate.is_file():
                    return False
            mime, _ = mimetypes.guess_type(str(candidate))
            content_type = mime or "application/octet-stream"
            if content_type.startswith("text/") or content_type == "application/javascript":
                content_type = f"{content_type}; charset=utf-8"
            data = candidate.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.end_headers()
            self.wfile.write(data)
            return True

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            req_date = (params.get("date") or [None])[0]

            if parsed.path.startswith("/api/"):
                if parsed.path == "/api/health":
                    self._send_json({"status": "ok"})
                    return

                with WingmanDB(db_path) as db:
                    if parsed.path == "/api/summary":
                        summary = db.get_daily_summary(local_date=req_date)
                        profile = HerAnalyzerAgent.load_profile(db)
                        tone = profile.dominant_tone if profile else "unknown"
                        self._send_json({"target": target_username, "tone": tone, **summary})
                        return

                    if parsed.path == "/api/analytics":
                        summary = db.get_daily_summary(local_date=req_date)
                        profile = HerAnalyzerAgent.load_profile(db)
                        profile_dict = json.loads(profile.to_json()) if profile else None
                        self._send_json(
                            {
                                "target": target_username,
                                "daily_cap": daily_cap,
                                "bot_status": db.get_meta("bot_status", "unknown"),
                                "profile": profile_dict,
                                "stats": db.get_stats(),
                                "multi_day": db.get_multi_day_stats(days=7),
                                "summary": summary,
                            }
                        )
                        return

                    if parsed.path == "/api/pairs":
                        q = (params.get("q") or [""])[0]
                        self._send_json({"pairs": db.search_real_style_pairs(query=q, limit=120)})
                        return

                    if parsed.path == "/api/reels":
                        self._send_json(
                            {
                                "sent_reels": db.get_sent_reels_history(limit=80),
                                "her_reels": list(reversed(db.get_her_reels(limit=80))),
                            }
                        )
                        return

                    self._send_json({"error": "Not found"}, status=404)
                    return

            if self._serve_dist_file(parsed.path):
                return

            page = render_dashboard_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page)

    try:
        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    except OSError as exc:
        logger.warning("Could not start dashboard on port %d: %s", port, exc)
        return None

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    logger.info("Frontend analytics dashboard running at http://localhost:%d", port)
    return server
