# Architecture — Krikbuzz Live

```
Mobile / Desktop PWA (React + Service Worker)
   │
   ├── REST (/api/*) ───────────────► FastAPI Instances (stateless HTTP)
   │                                      │
   └── WebSocket (/ws?matchId&since) ─────┼──► MatchHub (in-process asyncio.Queues)
                                          │         ▲
                                          │         │ Redis Pub/Sub (krikbuzz:match:*)
                                          │         ▼
                                   PostgreSQL (Source of Truth)
                                          ▲
                                          │ Single-Leader Simulator (Redis NX lock)
                                   BallSimulator (1 ball / 3s, loops forever)
                                          │
                                          └──► Async AI Tasks (non-blocking commentary,
                                               innings summaries, chat moderation, grounded Q&A)
```

## Data Model
- `users(id, email UNIQUE, name, pw, role)` — scrypt salted password hash, server-controlled `fan` / `admin` role.
- `balls(id, match_id, seq UNIQUE(match_id, seq), innings, over_number, ball_in_over, batter, bowler, kind, bat_runs, extras, total, wicket, legal, commentary)` — indexed on `(match_id, innings, over_number)` and `(match_id, seq)`.
- `predictions(id, match_id, user_id, innings, over_number, bucket, points)` — `UNIQUE(match_id, user_id, innings, over_number)` prevents double predictions at the DB level.
- `chat_messages(id, match_id, user_id, name, text, created_at)` — indexed on `(match_id, created_at)`.
- `innings_summaries(id, match_id, innings, score_text, highlights_json, created_at)` — `UNIQUE(match_id, innings)`.
- `push_subscriptions(id, match_id, user_id, endpoint UNIQUE, subscription_json, created_at)`.

## Walkthrough Core Questions

### 1. How a reconnecting fan gets every missed ball in order without gaps or duplicates
When a client connects to `/ws?matchId=demo&since=N`:
1. **Subscribe first**: `hub.subscribe(matchId)` registers a bounded `asyncio.Queue` *before* querying the database. Any live ball published during the DB read is buffered in that queue.
2. **Durable DB replay**: The handler queries `balls` where `match_id = 'demo' AND seq > N ORDER BY seq` and streams them in order, updating `last_sent`.
3. **Drain & deduplicate**: The handler drains the queue in FIFO order, skipping any ball where `msg["seq"] <= last_sent`. A ball committed between steps 1 and 2 appears in both the DB query and the queue; `seq <= last_sent` drops the duplicate while guaranteeing zero missed balls.

### 2. How we stop the AI from inventing stats ("Ask the match" & commentary)
- **Database-computed Fact Sheet**: Before any question is answered, `compute_scoreboard()` builds the exact match fact sheet (runs, wickets, legal-ball overs, run rate, batter runs/balls/4s/6s/SR, bowler overs/runs/wickets/economy, fall of wickets, over totals) directly in Python from stored `Ball` rows.
- **Deterministic fast-path + refusal list**: Standard queries (top scorer, leading wicket-taker, specific player stats, score, RR, RRR, last over, boundaries) are answered deterministically from the Fact Sheet. Off-data topics (weather, toss, stadium, future predictions, player age) are refused immediately.
- **Numeric-verification guardrail**: When an LLM is configured (`GEMINI_API_KEY` / `GROQ_API_KEY` / `OPENROUTER_API_KEY`) for open-ended questions, commentary, or innings summaries, `verify_grounded_numbers()` extracts every numeric token from the LLM output and rejects the output if **any** number does not exist in the Fact Sheet, falling back to a deterministic template or refusal.
- **Non-blocking commentary**: `sim.step()` commits the ball and publishes it over WebSocket *first*, then spawns commentary generation asynchronously so external LLM latency never slows the <1s live feed.

### 3. What breaks first at 100,000 fans (and how we scale)
1. **Single-process socket & event-loop saturation**: One FastAPI/uvicorn process cannot hold 100k concurrent WebSocket connections or loop over 100k `asyncio.Queue`s on one thread.
   - *Implemented*: Redis Pub/Sub (`REDIS_URL`) + Redis distributed simulator leader lock (`krikbuzz:sim:leader`) + Redis sliding-window rate limiter lets us run N horizontal WebSocket gateway instances (demonstrated in `docker-compose.yml` with `app` + `app2`).
   - *Next at 100k*: Shard matches across dedicated WS gateway pods behind an L7 load balancer (sticky/consistent routing or stateless Redis fan-out), or offload fan-out to a dedicated Go/Rust/Centrifugo/managed pub-sub edge layer.
2. **Thundering herd on `/scoreboard` & DB reconnect replay**:
   - *Implemented*: Each `"ball"` WS payload embeds the precomputed `scoreboard` snapshot so connected clients do **zero** HTTP polls per ball, and `GET /api/matches/:id/scoreboard` is cached by `last_seq`.
   - *Next at 100k*: Serve reconnect replay (`balls?since=N`) from Redis Streams / edge cache + Postgres read replicas, and stagger client reconnect jitter so a brief network blip doesn't cause 100k simultaneous DB queries.
