# InstaWingman AI

Multi-agent Instagram DM & Reel automation that analyzes her complete chat & reel history, replies in your real Hinglish style (`"tum"` addressing, clean plain text in casual chats), reacts situationally to incoming reels, sends tone-matched reels across randomized peak windows + mutual reel bursts, and serves a React analytics dashboard.

## Architecture

- **HerAnalyzerAgent** ([analyzer_agent.py](instawingman/agents/analyzer_agent.py)): Analyzes her complete past chat messages and shared reels (from Instagram DM history or JSON export) to build `HerProfile` (`dominant_tone`, `top_emojis`, `interests`, `recommended_hashtags`, `reply_guidance`, `chat_summary`) and classifies live incoming message tone.
- **MemoryAgent** ([memory_agent.py](instawingman/agents/memory_agent.py)): Maintains rolling chat memory in SQLite (`wingman.db`) and retrieves relevant real `(her, me)` turns (prioritizing actual DM history over seed examples).
- **StyleMimicAgent** ([style_mimic_agent.py](instawingman/agents/style_mimic_agent.py)): Generates 1–2 short Hinglish DM bubbles matching your real style (`"tum"` addressing, no skull emojis, plain text without forced emojis in casual chatting).
- **ReelReplyAgent** ([reel_reply_agent.py](instawingman/agents/reel_reply_agent.py)): Handles incoming reels (`clip`, `media_share`, `xma_clip`, `xma_media_share`, `felix_share`) with situational emoji reactions (`😂`, `❤️`, `🥹`, `🔥`, `🫶`, `✨`, etc.), quick situational replies, or `yt-dlp` + Gemini video watching (with caption fallback). When she sends a burst of multiple reels, reacts to earlier ones and replies naturally to the latest one.
- **ReelFinderAgent** ([reel_finder_agent.py](instawingman/agents/reel_finder_agent.py)): Sends tone-matched reels during randomized peak windows (`PEAK_REEL_HOURS=8,13,14,20`, randomized `DAILY_CAP_MIN..DAILY_CAP_MAX`, `PEAK_HOURLY_MIN..PEAK_HOURLY_MAX`, and `PEAK_INTERVAL_MIN_SEC..PEAK_INTERVAL_MAX_SEC`), sends zero unsolicited off-peak reels (`OFFPEAK_DAILY_CAP=0`), and mirrors her when she sends 2+ reels continuously (`MUTUAL_REEL_WINDOW_SEC`).
- **WingmanOrchestrator** ([orchestrator.py](instawingman/orchestrator.py)): Coordinates fast daytime replies (`INSTANT_START_HOUR..INSTANT_END_HOUR`, `2–8s`), adaptive polling, active-chat mode, `activity_log` tracking, and optional once-a-day Telegram updates ([reporter.py](instawingman/reporter.py)).
- **React Analytics Frontend** (`frontend/` + [dashboard.py](instawingman/dashboard.py)): Served at `http://localhost:8080` with KPI cards, her tone profile, 7-day activity chart, daily replies/reels log, searchable chat history explorer, and sent/received reels history.

## Common Commands

```powershell
# 1. Install Python dependencies & build React UI (already built in frontend/dist)
pip install -r requirements.txt
cd frontend; npm install; npm run build; cd ..

# 2. Sync & analyze complete Instagram DM + reel history
python wingman.py --analyze-full

# 3. Preview a simulated reply locally (no IG login)
python wingman.py --simulate "kab dilaoge hoodie"

# 4. Run live automation + React UI (http://localhost:8080)
python wingman.py

# 5. View React UI standalone (no IG login) or print daily CLI report
python wingman.py --ui
python wingman.py --report
```

## 24/7 Cloud Deployment (Railway / Render from GitHub)

> **Security:** `.gitignore` ignores `.env`, `*.db`, and `ig_session.json`. Never commit secrets to GitHub—always enter `IG_USERNAME`, `IG_PASSWORD`, `IG_SESSION_ID`, `TARGET_USERNAME`, `GEMINI_API_KEY`, and `TELEGRAM_BOT_TOKEN` in the Railway/Render Dashboard Environment Variables.

### Option A: Railway (Recommended — Docker + Persistent Volume)
1. Push this repository to a **private** GitHub repo.
2. In [Railway](https://railway.app/), click **New Project -> Deploy from GitHub repo** and select your repo (`railway.toml` + `Dockerfile` are auto-detected).
3. Attach a **Volume** mounted at `/app/state`.
4. Add environment variables in Railway:
   - `TZ=Asia/Kolkata`
   - `DB_FILE=/app/state/wingman.db`
   - `SESSION_FILE=/app/state/ig_session.json`
   - `IG_USERNAME`, `IG_PASSWORD`, `IG_SESSION_ID`, `TARGET_USERNAME`, `GEMINI_API_KEY`
   - Optional daily digest: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DAILY_REPORT_HOUR=22`
5. Generate a public domain in Railway Networking to view your React analytics dashboard live 24/7.

### Option B: Render (Blueprint via `render.yaml`)
1. Push this repository to a **private** GitHub repo.
2. In [Render](https://render.com/), click **New + -> Blueprint**, connect your repo (`render.yaml` configures the Docker web service, `/api/health` check, `TZ=Asia/Kolkata`, and the `/app/state` persistent disk).
3. Fill in the prompted secret env vars (`IG_USERNAME`, `IG_PASSWORD`, `IG_SESSION_ID`, `TARGET_USERNAME`, `GEMINI_API_KEY`, and optional Telegram credentials).

### Option C: Docker on Your Own VPS
```bash
mkdir -p state
cp wingman.db ig_session.json state/
docker compose up -d --build
docker compose logs -f
```

## Tests

```powershell
pytest -v
```
