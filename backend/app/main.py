"""Krikbuzz Live FastAPI application, contract routes, and WebSocket hub."""
from contextlib import asynccontextmanager
from datetime import timedelta
import json
import pathlib
import asyncio
import logging
from fastapi import Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import active_ai_provider, answer_match_question, get_ai_metrics, moderate_chat
from app.auth import (
    create_token_payload,
    get_current_user,
    hash_password,
    require_admin,
    require_moderator_or_admin,
    verify_password,
)
from app.config import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    CORS_ORIGINS,
    INSTANCE_ID,
    SIM_AUTOSTART,
    validate_startup_config,
)
from app.db import (
    AuditLog,
    Base,
    Ball,
    ChatMessage,
    InningsSummary,
    MatchState,
    Prediction,
    PushSubscription,
    SessionLocal,
    User,
    engine,
    get_db,
    now_utc,
)
from app.hub import hub
from app.scoreboard import TEAM_NAMES, ball_to_dict, compute_over_summary, compute_scoreboard
from app.simulator import BUCKETS, TEAMS, sim


async def _ensure_schema_columns(conn) -> None:
    """Safely add new columns to existing SQLite/Postgres databases without wiping data."""
    dialect = conn.dialect.name
    alters = [
        ("users", "is_banned", "BOOLEAN DEFAULT FALSE"),
        ("users", "muted_until", "TIMESTAMP WITH TIME ZONE" if dialect == "postgresql" else "DATETIME"),
        ("chat_messages", "is_deleted", "BOOLEAN DEFAULT FALSE"),
    ]
    if dialect == "postgresql":
        for table, col, col_type in alters:
            await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {col_type}"))
    else:
        for table, col, col_type in alters:
            cols = {row[1] for row in (await conn.execute(text(f"PRAGMA table_info({table})"))).all()}
            if col not in cols:
                await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}"))


async def record_audit(
    db: AsyncSession,
    actor: User | None,
    action: str,
    target: str,
    outcome: str,
    detail: str | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_id=actor.id if actor else None,
            actor_email=actor.email if actor else "system",
            actor_role=actor.role if actor else "system",
            action=action,
            target=target,
            outcome=outcome,
            detail=detail[:400] if detail else None,
        )
    )
    await db.commit()


async def start_simulator_for_lifespan() -> None:
    if hub._redis_configured and not hub.redis:
        logging.getLogger("krikbuzz.main").error(
            "Redis is unavailable but REDIS_URL is configured; refusing to start the simulator"
        )
        await hub.set_sim_running(False)
        return

    await hub.set_sim_running(bool(SIM_AUTOSTART))
    if not SIM_AUTOSTART:
        return

    if hub.redis:
        await hub.acquire_leader_lock(
            ttl_seconds=max(10, int(sim.interval * 4)),
            fencing_floor=await sim.get_fencing_floor(),
        )
    sim.start()


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_startup_config()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await _ensure_schema_columns(conn)

    async with SessionLocal() as db:
        existing = (await db.execute(select(User).where(User.email == ADMIN_EMAIL))).scalar_one_or_none()
        if existing:
            # Bootstrap identity is reserved as admin, but do not silently rotate
            # credentials or clear moderation state on every process restart.
            if existing.role != "admin":
                existing.role = "admin"
                await db.commit()
        else:
            db.add(User(email=ADMIN_EMAIL, name="Admin", pw=hash_password(ADMIN_PASSWORD), role="admin"))
            await db.commit()

    hub.set_control_handler(sim.control)
    hub.set_fencing_floor_provider(sim.get_fencing_floor)
    await hub.start()
    await sim.restore_from_db()
    await start_simulator_for_lifespan()
    yield
    await sim.stop_async()
    await hub.stop()
    await engine.dispose()


app = FastAPI(title="Krikbuzz Live", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


# ---------- schemas ----------
class SignupBody(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=100)
    name: str = Field(min_length=1, max_length=80)

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, password: str) -> str:
        if not any(c.islower() for c in password):
            raise ValueError("Password must contain a lowercase letter")
        if not any(c.isupper() for c in password):
            raise ValueError("Password must contain an uppercase letter")
        if not any(c.isdigit() for c in password):
            raise ValueError("Password must contain a digit")
        if not any(not c.isalnum() for c in password):
            raise ValueError("Password must contain a special character")
        return password


class LoginBody(BaseModel):
    email: str
    password: str


class PredictionBody(BaseModel):
    innings: int = Field(ge=1)
    over: int = Field(ge=1, le=20)
    bucket: str


class ChatBody(BaseModel):
    text: str = Field(min_length=1, max_length=200)


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=200)


class SimCmd(BaseModel):
    action: str = "start"


class PushSubscribeBody(BaseModel):
    matchId: str = "demo"
    subscription: dict


class RoleChangeBody(BaseModel):
    role: str = Field(pattern=r"^(fan|moderator|admin)$")


class ModerateUserBody(BaseModel):
    action: str = Field(pattern=r"^(ban|unban|mute|unmute)$")
    minutes: int = Field(default=15, ge=1, le=10080)


class AdminConfigBody(BaseModel):
    simInterval: float = Field(ge=0.2, le=30.0)


# ---------- health & auth ----------
@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.get("/api/ready")
async def readiness(db: AsyncSession = Depends(get_db)):
    try:
        await db.execute(text("SELECT 1"))
        database_ready = True
    except Exception:
        database_ready = False

    redis_ready = True
    if hub.redis:
        try:
            await hub.redis.ping()
        except Exception:
            redis_ready = False
    elif hub._redis_configured:
        redis_ready = False

    ready = database_ready and redis_ready
    status_code = 200 if ready else 503
    return JSONResponse(
        status_code=status_code,
        content={"status": "ready" if ready else "not_ready", "database": database_ready, "redis": redis_ready},
    )


@app.get("/api/status")
async def service_status(_admin: User = Depends(require_admin)):
    return {
        "status": "ok",
        "instance": INSTANCE_ID,
        "redis": bool(hub.redis),
        "aiProvider": active_ai_provider(),
        "simRunning": await hub.is_sim_running(),
        "leader": await hub.is_leader(),
        "simInterval": sim.interval,
        "seq": sim.seq,
        "clients": len(hub.subs["demo"]),
    }


@app.post("/api/auth/signup", status_code=201)
async def signup(body: SignupBody, db: AsyncSession = Depends(get_db)):
    email = body.email.strip().lower()
    if (await db.execute(select(User).where(User.email == email))).scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Email already registered")
    user = User(email=email, name=body.name.strip(), pw=hash_password(body.password), role="fan")
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered")
    await db.refresh(user)
    return create_token_payload(user)


@app.post("/api/auth/login")
async def login(body: LoginBody, db: AsyncSession = Depends(get_db)):
    email = body.email.strip().lower()
    allowed, remaining = await hub.check_login_limit(email)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Try again in 15 minutes.",
        )
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not user or not verify_password(body.password, user.pw):
        await hub.record_login_failure(email)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if user.is_banned:
        await hub.record_login_failure(email)
        raise HTTPException(status_code=403, detail="Account is banned")
    await hub.clear_login_failures(email)
    return create_token_payload(user)


# ---------- matches / balls / realtime ----------
@app.get("/api/matches")
async def list_matches():
    return [
        {
            "id": "demo",
            "title": f"{TEAM_NAMES[0]} vs {TEAM_NAMES[1]} (Simulated T20)",
            "status": "live",
            "format": "T20 (Simulated Demo)",
            "venue": "Simulated Match Centre (Demo)",
            "innings": sim.inn,
            "seq": sim.seq,
            "simRunning": await hub.is_sim_running(),
            "teams": list(TEAM_NAMES),
            "rosters": {TEAM_NAMES[0]: TEAMS[0], TEAM_NAMES[1]: TEAMS[1]},
        }
    ]


async def fetch_balls_since(db: AsyncSession, match_id: str, since: int, limit: int = 5000) -> list[Ball]:
    effective_since = max(0, since)
    return (
        await db.execute(
            select(Ball).where(Ball.match_id == match_id, Ball.seq > effective_since).order_by(Ball.seq).limit(limit)
        )
    ).scalars().all()


@app.get("/api/matches/{match_id}/balls")
async def get_balls(match_id: str, since: int = Query(0), limit: int = Query(5000, ge=1, le=10000), db: AsyncSession = Depends(get_db)):
    rows = await fetch_balls_since(db, match_id, since, limit=limit)
    return {"balls": [ball_to_dict(b) for b in rows]}


@app.websocket("/ws")
async def match_ws(websocket: WebSocket, matchId: str = "demo", since: int = 0):
    await websocket.accept()
    # 1) Subscribe FIRST so any ball committed during DB replay is buffered in `q`
    q = hub.subscribe(matchId)
    try:
        effective_since = max(0, since)
        async with SessionLocal() as db:
            db_max_seq = int((await db.execute(select(func.max(Ball.seq)).where(Ball.match_id == matchId))).scalar() or 0)
            replay = await fetch_balls_since(db, matchId, effective_since)
        # If client passed since > db_max_seq, clamp last_sent so future live balls aren't skipped
        last_sent = min(effective_since, db_max_seq)
        for b in replay:
            await websocket.send_json(ball_to_dict(b))
            last_sent = b.seq

        # 2) Drain buffered + live events, deduplicating by seq so nothing is missed or repeated
        while True:
            try:
                msg = await asyncio.wait_for(q.get(), timeout=20.0)
            except asyncio.TimeoutError:
                await websocket.send_json({"type": "ping"})
                continue
            if msg is None:
                await websocket.close(code=1008, reason="Slow consumer")
                break
            if msg.get("type") == "ball":
                seq = msg.get("seq", 0)
                if seq <= last_sent:
                    continue
                last_sent = seq
            await websocket.send_json(msg)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.unsubscribe(matchId, q)


# ---------- scoreboard & summaries ----------
async def _load_match_fact_sheet(db: AsyncSession, match_id: str) -> dict:
    inn = (await db.execute(select(func.max(Ball.innings)).where(Ball.match_id == match_id))).scalar()
    if not inn:
        return compute_scoreboard([], 0, None)
    balls = (
        await db.execute(select(Ball).where(Ball.match_id == match_id, Ball.innings == inn).order_by(Ball.seq))
    ).scalars().all()
    prev_runs = None
    prev_ov_summary: list[dict] = []
    if inn % 2 == 0:
        prev_balls = (
            await db.execute(
                select(Ball).where(Ball.match_id == match_id, Ball.innings == inn - 1).order_by(Ball.seq)
            )
        ).scalars().all()
        prev_runs = sum(b.total for b in prev_balls)
        prev_ov_summary = compute_over_summary(prev_balls)
    board = compute_scoreboard(balls, inn, prev_runs, prev_ov_summary)
    board["sources"] = {
        "scorecard": "computed from stored Ball records",
        "matchMetadata": "match=demo, source=database",
        "ballHistory": "computed from stored Ball records",
    }
    return board


@app.get("/api/matches/{match_id}/scoreboard")
async def get_scoreboard(match_id: str, db: AsyncSession = Depends(get_db)):
    latest_seq = (await db.execute(select(func.max(Ball.seq)).where(Ball.match_id == match_id))).scalar() or 0
    cached = hub.get_cached_scoreboard(match_id, expected_seq=latest_seq)
    if cached:
        return cached
    board = await _load_match_fact_sheet(db, match_id)
    if latest_seq:
        hub.set_cached_scoreboard(match_id, latest_seq, board)
    return board


@app.get("/api/matches/{match_id}/summaries")
async def get_innings_summaries(match_id: str, db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(InningsSummary).where(InningsSummary.match_id == match_id).order_by(InningsSummary.innings.desc()).limit(6)
        )
    ).scalars().all()
    return {
        "summaries": [
            {
                "innings": s.innings,
                "score": s.score_text,
                "highlights": json.loads(s.highlights_json),
                "createdAt": s.created_at.isoformat(),
            }
            for s in rows
        ]
    }


# ---------- predictions / leaderboard ----------
@app.post("/api/matches/{match_id}/predictions", status_code=201)
async def create_prediction(
    match_id: str,
    body: PredictionBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if match_id != "demo":
        raise HTTPException(status_code=404, detail="Unknown match")
    if body.bucket not in BUCKETS:
        raise HTTPException(status_code=422, detail="bucket must be 0-5, 6-10 or 11+")

    cutoff = (
        await db.execute(select(MatchState).where(MatchState.match_id == match_id).with_for_update())
    ).scalar_one_or_none()
    current_innings = cutoff.innings if cutoff else sim.inn
    current_over = cutoff.over_number if cutoff else sim.over

    if body.innings < current_innings or body.innings > current_innings + 1:
        raise HTTPException(status_code=409, detail="Predictions are locked outside the active or next innings")
    if body.innings == current_innings and body.over <= current_over:
        raise HTTPException(status_code=409, detail="Predictions for this over are locked")

    started = (
        await db.execute(
            select(func.count())
            .select_from(Ball)
            .where(Ball.match_id == match_id, Ball.innings == body.innings, Ball.over_number == body.over)
        )
    ).scalar()
    if started:
        raise HTTPException(status_code=409, detail="Predictions for this over are locked")

    db.add(
        Prediction(
            match_id=match_id,
            user_id=user.id,
            innings=body.innings,
            over_number=body.over,
            bucket=body.bucket,
        )
    )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="You already predicted this over")

    return {"ok": True, "innings": body.innings, "over": body.over, "bucket": body.bucket}


@app.get("/api/matches/{match_id}/predictions/me")
async def my_predictions(match_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(Prediction)
            .where(Prediction.match_id == match_id, Prediction.user_id == user.id)
            .order_by(Prediction.innings.desc(), Prediction.over_number.desc())
            .limit(20)
        )
    ).scalars().all()
    return {
        "predictions": [
            {"innings": p.innings, "over": p.over_number, "bucket": p.bucket, "points": p.points}
            for p in rows
        ]
    }


@app.get("/api/matches/{match_id}/leaderboard")
async def get_leaderboard(match_id: str, db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(
                User.id,
                User.name,
                func.coalesce(func.sum(Prediction.points), 0),
                func.sum(func.coalesce(Prediction.points, 0) // 10),
            )
            .join(Prediction, Prediction.user_id == User.id)
            .where(Prediction.match_id == match_id)
            .group_by(User.id, User.name)
        )
    ).all()
    ordered = sorted(rows, key=lambda r: (-int(r[2]), -int(r[3]), r[0]))
    return {
        "leaderboard": [
            {
                "rank": idx + 1,
                "userId": r[0],
                "name": r[1],
                "points": int(r[2]),
                "correct": int(r[3]),
            }
            for idx, r in enumerate(ordered)
        ]
    }


# ---------- fan profile (private to authenticated user) ----------
async def _build_profile_payload(db: AsyncSession, user: User, match_id: str = "demo") -> dict:
    preds = (
        await db.execute(
            select(Prediction)
            .where(Prediction.match_id == match_id, Prediction.user_id == user.id)
            .order_by(Prediction.innings.desc(), Prediction.over_number.desc())
            .limit(50)
        )
    ).scalars().all()
    scored = [p for p in preds if p.points is not None]
    exact = sum(1 for p in scored if p.points == 10)
    adjacent = sum(1 for p in scored if p.points == 3)
    total_points = sum(int(p.points or 0) for p in scored)
    accuracy = round((exact / len(scored)) * 100, 1) if scored else 0.0

    lb_rows = (
        await db.execute(
            select(
                User.id,
                func.coalesce(func.sum(Prediction.points), 0),
                func.sum(func.coalesce(Prediction.points, 0) // 10),
            )
            .join(Prediction, Prediction.user_id == User.id)
            .where(Prediction.match_id == match_id)
            .group_by(User.id)
        )
    ).all()
    ordered_lb = sorted(lb_rows, key=lambda r: (-int(r[1]), -int(r[2]), r[0]))
    rank = next((idx + 1 for idx, r in enumerate(ordered_lb) if r[0] == user.id), None)

    chats = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.match_id == match_id, ChatMessage.user_id == user.id, ChatMessage.is_deleted.is_(False))
            .order_by(ChatMessage.id.desc())
            .limit(20)
        )
    ).scalars().all()
    chat_count = (
        await db.execute(
            select(func.count())
            .select_from(ChatMessage)
            .where(ChatMessage.match_id == match_id, ChatMessage.user_id == user.id, ChatMessage.is_deleted.is_(False))
        )
    ).scalar() or 0

    return {
        "user": {
            "id": user.id,
            "email": user.email,
            "name": user.name,
            "role": user.role,
            "mutedUntil": user.muted_until.isoformat() if user.muted_until else None,
        },
        "stats": {
            "totalPredictions": len(preds),
            "scoredPredictions": len(scored),
            "exactHits": exact,
            "adjacentHits": adjacent,
            "accuracyPct": accuracy,
            "totalPoints": total_points,
            "leaderboardRank": rank,
            "chatCount": int(chat_count),
        },
        "predictions": [
            {"innings": p.innings, "over": p.over_number, "bucket": p.bucket, "points": p.points}
            for p in preds
        ],
        "recentChats": [
            {"id": c.id, "text": c.text, "at": c.created_at.isoformat()}
            for c in chats
        ],
    }


@app.get("/api/profile/me")
@app.get("/api/matches/{match_id}/profile/me")
async def get_my_profile(match_id: str = "demo", user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _build_profile_payload(db, user, match_id)


@app.get("/api/users/{user_id}/profile")
async def get_user_profile_restricted(
    user_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if user_id != user.id:
        raise HTTPException(status_code=403, detail="Cannot access another user's private profile")
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    return await _build_profile_payload(db, target, "demo")


# ---------- fan chat ----------
@app.post("/api/matches/{match_id}/chat", status_code=201)
async def post_chat(
    match_id: str,
    body: ChatBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if match_id != "demo":
        raise HTTPException(status_code=404, detail="Unknown match")
    if user.muted_until:
        muted_until = user.muted_until
        if muted_until.tzinfo is None:
            muted_until = muted_until.replace(tzinfo=now_utc().tzinfo)
        if muted_until > now_utc():
            raise HTTPException(status_code=403, detail="You are muted from chat")

    allowed_rate = await hub.check_rate_limit(user.id, limit=5, window_seconds=10)
    if not allowed_rate:
        raise HTTPException(status_code=429, detail="Rate limit: 5 messages per 10 seconds")

    ok, reason = await moderate_chat(body.text)
    if not ok:
        await record_audit(db, user, "chat_blocked", f"match:{match_id}", "blocked", reason)
        raise HTTPException(status_code=422, detail=reason)

    msg_row = ChatMessage(match_id=match_id, user_id=user.id, name=user.name, text=body.text.strip())
    db.add(msg_row)
    await db.commit()
    await db.refresh(msg_row)

    payload = {
        "type": "chat",
        "id": msg_row.id,
        "name": user.name,
        "text": msg_row.text,
        "at": msg_row.created_at.isoformat(),
    }
    await hub.publish(match_id, payload)
    return payload


@app.get("/api/matches/{match_id}/chat")
async def get_chat_history(match_id: str, db: AsyncSession = Depends(get_db)):
    rows = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.match_id == match_id, ChatMessage.is_deleted.is_(False))
            .order_by(ChatMessage.id.desc())
            .limit(50)
        )
    ).scalars().all()
    return {
        "messages": [
            {"id": m.id, "name": m.name, "text": m.text, "at": m.created_at.isoformat()}
            for m in reversed(rows)
        ]
    }


@app.delete("/api/matches/{match_id}/chat/{msg_id}")
async def delete_chat_message(
    match_id: str,
    msg_id: int,
    actor: User = Depends(require_moderator_or_admin),
    db: AsyncSession = Depends(get_db),
):
    msg = await db.get(ChatMessage, msg_id)
    if not msg or msg.match_id != match_id:
        raise HTTPException(status_code=404, detail="Message not found")
    msg.is_deleted = True
    await db.commit()
    await record_audit(db, actor, "chat_delete", f"chat:{msg_id}", "success", f"deleted msg by user:{msg.user_id}")
    await hub.publish(match_id, {"type": "chat_delete", "id": msg_id})
    return {"ok": True, "id": msg_id}


# ---------- ask the match ----------
@app.post("/api/matches/{match_id}/ask")
async def ask_match(request: Request, match_id: str, body: AskBody, db: AsyncSession = Depends(get_db)):
    if match_id != "demo":
        raise HTTPException(status_code=404, detail="Unknown match")
    ip = request.client.host if request.client else "unknown"
    if not await hub.check_named_limit(f"ask:{ip}", limit=20, window_seconds=60):
        raise HTTPException(status_code=429, detail="Ask rate limit exceeded")
    fact_sheet = await _load_match_fact_sheet(db, match_id)
    answer = await answer_match_question(body.question, fact_sheet)
    return {"answer": answer}


@app.get("/api/ai/status")
async def ai_status(_admin: User = Depends(require_admin)):
    return {"provider": active_ai_provider(), "metrics": get_ai_metrics()}


# ---------- push subscription (bonus) ----------
@app.post("/api/push/subscribe", status_code=201)
async def subscribe_push(
    body: PushSubscribeBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if body.matchId != "demo":
        raise HTTPException(status_code=404, detail="Unknown match")
    endpoint = str(body.subscription.get("endpoint", "")).strip()
    if not endpoint:
        raise HTTPException(status_code=422, detail="Subscription endpoint is required")
    existing = (await db.execute(select(PushSubscription).where(PushSubscription.endpoint == endpoint))).scalar_one_or_none()
    if not existing:
        db.add(
            PushSubscription(
                match_id=body.matchId,
                user_id=user.id,
                endpoint=endpoint,
                subscription_json=json.dumps(body.subscription),
            )
        )
        await db.commit()
    return {"ok": True}


# ---------- admin simulator, RBAC, moderation & audit logs ----------
@app.post("/api/matches/{match_id}/simulate")
async def control_simulator(
    match_id: str,
    body: SimCmd = SimCmd(),
    actor: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    if match_id != "demo":
        raise HTTPException(status_code=404, detail="Unknown match")
    if body.action not in ("start", "stop", "step"):
        await record_audit(db, actor, "sim_invalid", f"match:{match_id}", "error", f"action={body.action}")
        raise HTTPException(status_code=422, detail="action must be start, stop, or step")
    try:
        result = await hub.execute_simulator_control(body.action)
    except TimeoutError as exc:
        await record_audit(db, actor, f"sim_{body.action}", f"match:{match_id}", "timeout", str(exc))
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except RuntimeError as exc:
        await record_audit(db, actor, f"sim_{body.action}", f"match:{match_id}", "unavailable", str(exc))
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not result.get("ok"):
        await record_audit(db, actor, f"sim_{body.action}", f"match:{match_id}", "error", result.get("error"))
        raise HTTPException(status_code=409, detail=result.get("error", "Simulator control failed"))
    await record_audit(
        db,
        actor,
        f"sim_{body.action}",
        f"match:{match_id}",
        "success",
        f"seq={result.get('seq')}",
    )
    return {k: v for k, v in result.items() if k != "ok"}


@app.get("/api/admin/users")
async def list_users(_admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(User).order_by(User.id))).scalars().all()
    return {
        "users": [
            {
                "id": u.id,
                "email": u.email,
                "name": u.name,
                "role": u.role,
                "isBanned": bool(u.is_banned),
                "mutedUntil": u.muted_until.isoformat() if u.muted_until else None,
            }
            for u in rows
        ]
    }


@app.patch("/api/admin/users/{user_id}/role")
async def change_user_role(
    user_id: int,
    body: RoleChangeBody,
    actor: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == actor.id and body.role != "admin":
        raise HTTPException(status_code=409, detail="Cannot remove your own admin role")
    prev_role = target.role
    target.role = body.role
    await db.commit()
    await record_audit(db, actor, "role_change", f"user:{user_id}", "success", f"{prev_role} -> {body.role}")
    return {"id": target.id, "role": target.role}


@app.post("/api/admin/users/{user_id}/moderate")
async def moderate_user(
    user_id: int,
    body: ModerateUserBody,
    actor: User = Depends(require_moderator_or_admin),
    db: AsyncSession = Depends(get_db),
):
    target = await db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.role == "admin":
        await record_audit(db, actor, f"user_{body.action}", f"user:{user_id}", "denied", "Cannot moderate admin")
        raise HTTPException(status_code=403, detail="Cannot ban or mute an admin")
    if body.action == "ban":
        target.is_banned = True
    elif body.action == "unban":
        target.is_banned = False
    elif body.action == "mute":
        target.muted_until = now_utc() + timedelta(minutes=body.minutes)
    elif body.action == "unmute":
        target.muted_until = None
    await db.commit()
    await record_audit(
        db,
        actor,
        f"user_{body.action}",
        f"user:{user_id}",
        "success",
        f"minutes={body.minutes}" if body.action == "mute" else None,
    )
    return {
        "id": target.id,
        "isBanned": bool(target.is_banned),
        "mutedUntil": target.muted_until.isoformat() if target.muted_until else None,
    }


@app.post("/api/admin/config")
async def update_admin_config(
    body: AdminConfigBody,
    actor: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    prev = sim.interval
    sim.interval = body.simInterval
    await record_audit(db, actor, "config_change", "simulator:interval", "success", f"{prev}s -> {body.simInterval}s")
    return {"simInterval": sim.interval}


@app.get("/api/admin/audit-logs")
async def get_audit_logs(_admin: User = Depends(require_admin), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(100))).scalars().all()
    return {
        "logs": [
            {
                "id": log.id,
                "actorId": log.actor_id,
                "actorEmail": log.actor_email,
                "actorRole": log.actor_role,
                "action": log.action,
                "target": log.target,
                "outcome": log.outcome,
                "detail": log.detail,
                "createdAt": log.created_at.isoformat(),
            }
            for log in rows
        ]
    }


# ---------- static SPA mount (Docker / single-service production) ----------
_static_dir = pathlib.Path(__file__).resolve().parent.parent / "static"
if _static_dir.exists():
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=_static_dir, html=True), name="web")
