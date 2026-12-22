# Code Walkthrough Guide — Krikbuzz Live

This guide maps the exact files and mechanisms covered in the 20-minute technical walkthrough.

---

## 1. Core Architecture Map

| Module | Responsibility | Key Symbols |
|---|---|---|
| [hub.py](backend/app/hub.py) | WebSocket fan-out, Redis Pub/Sub cross-instance bridge, leader lock, rate limiter, scoreboard cache | `MatchHub.subscribe`, `MatchHub.publish`, `MatchHub._local_fanout`, `MatchHub.acquire_leader_lock`, `MatchHub.check_rate_limit` |
| [simulator.py](backend/app/simulator.py) | Always-live cricket simulator, DB state recovery on restart, prediction scoring, non-blocking AI triggers | `BallSimulator.apply`, `BallSimulator.step`, `BallSimulator.restore_from_db`, `score_over` |
| [scoreboard.py](backend/app/scoreboard.py) | Pure cricket scorecard & over-by-over fact-sheet computation from stored `Ball` rows | `compute_scoreboard`, `compute_over_summary`, `ball_to_dict` |
| [ai.py](backend/app/ai.py) | Grounded commentary, chat moderation (with leetspeak normalization), Ask Q&A, innings summaries | `verify_grounded_numbers`, `moderate_chat`, `answer_match_question`, `generate_commentary`, `generate_innings_summary` |
| [main.py](backend/app/main.py) | FastAPI contract endpoints, JWT RBAC, `/ws` subscribe-first replay loop, static SPA mount | `match_ws`, `create_prediction`, `post_chat`, `ask_match`, `control_simulator` |

---

## 2. How a Reconnecting Fan Gets Every Missed Ball Without Gaps or Duplicates

Implemented in [`match_ws`](backend/app/main.py) and [`MatchHub`](backend/app/hub.py):

1. **Subscribe first (`hub.subscribe(matchId)`)**: The server registers a bounded `asyncio.Queue(maxsize=2048)` *before* querying the database. Any ball committed while the DB query is running is buffered in the queue.
2. **Clamped DB replay**: We compute `effective_since = max(0, since)` and fetch `db_max_seq`. If a client connects with `since > db_max_seq`, `last_sent` is clamped to `min(effective_since, db_max_seq)` so future live balls are never skipped.
3. **Stream replay & drain queue with `seq` deduplication**: All replayed DB rows are sent in ascending `seq` order, updating `last_sent`. Then the queue drains in FIFO order, skipping any ball where `msg["seq"] <= last_sent`. A ball committed between steps 1 and 2 appears in both places and is deduplicated once—zero gaps, zero duplicates.
4. **Slow-consumer backpressure**: If a stalled client fills its 2048-item queue, `_local_fanout` removes it from `subs` and pushes a `None` sentinel so `/ws` closes cleanly (`1008`) instead of silently dropping balls and breaking sequence continuity. The client then reconnects with `since=<lastSeq>` and replays cleanly.

---

## 3. How We Stop the AI From Inventing Stats

Implemented in [`scoreboard.py`](backend/app/scoreboard.py) and [`ai.py`](backend/app/ai.py):

1. **Single source of truth in Python**: `compute_scoreboard()` computes every run, wicket, legal-ball over (`lb // 6`.`lb % 6`), run rate, target, required rate, batter strike rate, bowler economy, and fall of wickets strictly from stored `Ball` rows.
2. **Deterministic fast-path + explicit refusal**: `deterministic_ask()` answers core stats queries directly from the Fact Sheet and immediately refuses off-data questions (weather, toss, stadium, future winner, player age/salary).
3. **Post-generation numeric verification (`verify_grounded_numbers`)**: Whenever an external LLM (`GEMINI_API_KEY`, `GROQ_API_KEY`, or `OPENROUTER_API_KEY`) generates commentary, open-ended answers, or innings highlights, `verify_grounded_numbers()` extracts every integer/decimal token from the LLM text and checks that it is a subset of numbers present in the computed Fact Sheet. Any invented stat triggers immediate rejection and deterministic fallback.
4. **Resilience & non-blocking feed**: `BallSimulator.step()` commits the ball and publishes the WebSocket event (with an embedded `scoreboard` snapshot) *first*, then schedules commentary in a background task with a tight `3.0s` timeout. Moderation and Ask also use `2.5s–4.0s` `httpx` timeouts with deterministic failover on LLM `503`/timeout spikes, and rate limiting (`429`) executes *before* any LLM moderation call.

---

## 4. What Breaks First at 100,000 Concurrent Fans (and How to Scale)

1. **Single-process WebSocket memory, file descriptors & event-loop fan-out**:
   - *Bottleneck*: One Python/uvicorn process iterating over 100,000 `asyncio.Queue`s and serializing JSON 100,000 times per ball saturates a single CPU core and hits OS socket limits.
   - *Current mitigation*: Redis Pub/Sub (`REDIS_URL`) + Redis distributed simulator leader lock (`krikbuzz:sim:leader`) allows horizontal scaling across multiple backend instances (demonstrated in `docker-compose.yml`).
   - *At 100,000 fans*: Move WebSocket termination to horizontally scaled stateless WS gateway pods behind an L7 load balancer (or a dedicated Go/Rust/Centrifugo edge fan-out tier), serialize the JSON payload *once* per ball before writing to sockets, and shard Redis Pub/Sub per match (`krikbuzz:match:{id}`).
2. **Database read/write contention & reconnect thundering herd**:
   - *Bottleneck*: 100,000 clients polling `/scoreboard` per ball or reconnecting simultaneously (`SELECT * FROM balls WHERE seq > ?`) overwhelms primary Postgres connections.
   - *Current mitigation*: Each WebSocket `"ball"` message embeds the precomputed `scoreboard` snapshot (0 HTTP polls per ball), and `/scoreboard` is cached by `last_seq`.
   - *At 100,000 fans*: Serve `balls?since=N` replay from Redis Streams / edge cache + Postgres read replicas, add client reconnect jitter (`0–3s`), and keep `seq` generation on a single writer/leader per match.
