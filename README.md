# Krikbuzz Live

Real-time, mobile-first cricket match centre with WebSocket ball fan-out, lossless reconnect replay, over predictions, AI-moderated fan chat, grounded "Ask the match" Q&A, Redis multi-instance pub/sub, and offline PWA support.

See [ARCHITECTURE.md](./ARCHITECTURE.md) for the system diagram and data model, and [WALKTHROUGH.md](./WALKTHROUGH.md) for the deep-dive interview guide (`hub.py`, `simulator.py`, `scoreboard.py`, `ai.py`, replay proof, anti-hallucination verifier, and 100k-fan scaling).

## Tech Stack
- **Frontend**: React 18, TypeScript, Vite, PWA Service Worker + Web Speech API + Web Notifications
- **Backend**: FastAPI (async), SQLAlchemy 2 async (`asyncpg` / `aiosqlite`), PyJWT + scrypt, `httpx`
- **Database & Scaling**: PostgreSQL (Neon / Docker) with SQLite local default, Redis Pub/Sub + leader lock (`REDIS_URL`)
- **AI**: Gemini / Groq / OpenRouter (via `GEMINI_API_KEY` / `GROQ_API_KEY` / `OPENROUTER_API_KEY`) with deterministic grounded fallback & strict numeric verification

## Run Locally

### 1. Backend
```bash
cd backend
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

# Set env vars (see .env.example)
$env:JWT_SECRET="<private-random-32-plus-character-secret>"
$env:ADMIN_EMAIL="<private-admin-email>"
$env:ADMIN_PASSWORD="<private-admin-password>"
uvicorn app.main:app --port 8000
```

### 2. Frontend
```bash
cd frontend
npm install
npm run dev   # http://localhost:5173 (proxies /api and /ws to :8000)
```

### 3. Multi-Instance Docker Compose (Postgres + Redis + 2 App Instances)
```bash
docker compose up --build
# Instance 1: http://localhost:8000
# Instance 2: http://localhost:8001 (shares Postgres + Redis Pub/Sub + Redis simulator leader lock)
```

### 4. Tests & 50-Client WebSocket Load Test
```bash
cd backend
PYTHONPATH=. pytest -v
python tests/load_test.py --http http://127.0.0.1:8000 --clients 50 --admin-email "<private-admin-email>" --admin-password "<private-admin-password>"
```

## Live Deployment & Verification
- **Live URL**: `<add-your-render-url-after-deploy>`
- **Render Keep-Alive Note**: Render free tier spins down after ~15 minutes of inactivity. Ping `GET /api/health` a few minutes before your demo/judging window to keep the instance warm.
- **50-Client WebSocket Load Test Results** (`backend/tests/load_test.py`):
  - Local `uvicorn` (`50` concurrent clients, `ws://127.0.0.1:8019`): **50/50 delivered, 0 errors** — `min: 133.8 ms`, `median: 154.6 ms`, `max: 165.9 ms` (`< 1000 ms` SLA).
  - Live Render (`wss://<your-render-host>`): *Run `python tests/load_test.py --http https://<your-render-host> --clients 50 --admin-email ... --admin-password ...` after deploying and paste the observed min/median/max latencies here.*

## Environment Variables & Test Logins
- Copy `.env.example` to `.env` (never commit `.env`).
- **Fan account**: Sign up via `POST /api/auth/signup` or the UI (`role="fan"` enforced server-side).
- **Admin account**: Bootstrapped on startup from `ADMIN_EMAIL` and `ADMIN_PASSWORD` Render environment variables (`role="admin"`). Credentials are private and must not be committed or documented in real deployments.

## Database migrations

The first Alembic revision represents the existing SQLAlchemy schema.

Do not blindly stamp an existing Neon database. Stamp `0001_initial` only after
confirming that the existing `create_all` tables and columns match the initial
schema and that no migration version table exists. For a fresh Neon database,
run `alembic upgrade head` directly. Existing databases should be inspected
against the SQLAlchemy metadata and migrations before any stamp or upgrade.

```bash
cd backend
alembic upgrade head
# Existing databases created by create_all should adopt the migration once:
alembic stamp 0001_initial
alembic upgrade head
alembic downgrade base
alembic upgrade head
```

Start with a strong `JWT_SECRET` (32+ characters) and bootstrap credentials supplied through private environment variables:

```bash
$env:JWT_SECRET="<private-random-32-plus-character-secret>"
$env:ADMIN_EMAIL="<private-admin-email>"
$env:ADMIN_PASSWORD="<private-admin-password>"
uvicorn app.main:app --port 8000
```

## Required API Contract
- `GET /api/health` → `{"status": "ok"}`
- `POST /api/auth/signup` `{email, password, name}` → `{"token", "user"}`
- `POST /api/auth/login` `{email, password}` → `{"token", "user"}`
- `GET /api/matches`
- `GET /api/matches/:id/balls?since=<seq>` → `{"balls": [...]}`
- `WS /ws?matchId=<id>&since=<seq>` → JSON messages with `"type": "ball"` and strictly increasing `"seq"`
- `POST /api/matches/:id/predictions` `{innings, over, bucket}` (`0-5`, `6-10`, `11+`)
- `GET /api/matches/:id/leaderboard`
- `POST /api/matches/:id/chat` `{text}` (rate limit 5/10s → `429`, moderation block → `422`)
- `POST /api/matches/:id/ask` `{question}` → `{"answer": "..."}`
- `POST /api/matches/:id/simulate` (admin only, `403` for fans)

## Feature Status
| Category | Feature | Status |
|---|---|---|
| Mandatory M1 | Auth & server-enforced roles (`fan`, `admin`) | Done |
| Mandatory M2 | Sequenced ball feed, legal-ball overs, live scoreboard | Done |
| Mandatory M3 | WebSocket <1s fan-out & lossless reconnect replay (`since=<seq>`) | Done |
| Mandatory M4 | Over predictions, auto-lock on over start, 10/3/0 scoring, leaderboard | Done |
| Mandatory M5 | Realtime fan chat, 5/10s rate limit (`429`), AI + rule moderation (`422`) | Done |
| Mandatory M6 | Non-blocking 1-line AI ball commentary & grounded Ask with numeric guardrails | Done |
| Mandatory M7 | Mobile-first responsive UI, loading/empty/error states, keyboard & ARIA basics | Done |
| Good-to-have G1 | Multi-instance scaling via Redis Pub/Sub + Redis leader lock & rate limit | Done |
| Good-to-have G2 | AI innings summary with 3 grounded highlights when innings ends | Done |
| Bonus | Offline PWA scorecard (`sw.js` + `manifest.webmanifest` + local cache) | Done |
| Bonus | Wicket push notifications (Service Worker + Browser Notifications API) | Done |
| Bonus | Voice "Ask the match" (Web Speech API + optional TTS reply) | Done |

## AI Usage Log
- Architecture planning, modular backend/frontend refactoring, test expansion, and PWA/Redis implementation assisted by Antigravity / Gemini coding assistant, with all contract endpoints, database schemas, and tests verified locally.
