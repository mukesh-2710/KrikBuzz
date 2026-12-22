"""Krikbuzz Live FastAPI application, contract routes, and WebSocket hub."""
from contextlib import asynccontextmanager
import json
import pathlib
import asyncio
from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import active_ai_provider, answer_match_question, moderate_chat
from app.auth import create_token_payload, get_current_user, hash_password, require_admin, verify_password
from app.config import ADMIN_EMAIL, ADMIN_PASSWORD, CORS_ORIGINS, INSTANCE_ID, SIM_AUTOSTART
from app.db import Base, Ball, ChatMessage, InningsSummary, Prediction, PushSubscription, SessionLocal, User, engine, get_db
from app.hub import hub
from app.scoreboard import TEAM_NAMES, ball_to_dict, compute_over_summary, compute_scoreboard
from app.simulator import BUCKETS, sim


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with SessionLocal() as db:
        if ADMIN_EMAIL and ADMIN_PASSWORD:
            existing = (await db.execute(select(User).where(User.email == ADMIN_EMAIL))).scalar_one_or_none()
            if not existing:
                db.add(User(email=ADMIN_EMAIL, name="Admin", pw=hash_password(ADMIN_PASSWORD), role="admin"))
                await db.commit()

    await hub.start()
    await sim.restore_from_db()
    if SIM_AUTOSTART:
        sim.start()
    yield
    await sim.stop_async()
    await hub.stop()
    await engine.dispose()


app = FastAPI(title="Krikbuzz Live", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- schemas ----------
class SignupBody(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=6, max_length=100)
    name: str = Field(min_length=1, max_length=80)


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


# ---------- health & auth ----------
@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.get("/api/status")
async def service_status():
    return {
        "status": "ok",
        "instance": INSTANCE_ID,
        "redis": bool(hub.redis),
        "aiProvider": active_ai_provider(),
        "simRunning": bool(sim.task),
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
    await db.commit()
    await db.refresh(user)
    return create_token_payload(user)


@app.post("/api/auth/login")
async def login(body: LoginBody, db: AsyncSession = Depends(get_db)):
    email = body.email.strip().lower()
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not user or not verify_password(body.password, user.pw):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return create_token_payload(user)


# ---------- matches / balls / realtime ----------
@app.get("/api/matches")
async def list_matches():
    return [
        {
            "id": "demo",
            "title": f"{TEAM_NAMES[0]} vs {TEAM_NAMES[1]} (Live Sim)",
            "status": "live",
            "innings": sim.inn,
            "seq": sim.seq,
            "teams": list(TEAM_NAMES),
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
    return compute_scoreboard(balls, inn, prev_runs, prev_ov_summary)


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

    started = (
        await db.execute(
            select(func.count())
            .select_from(Ball)
            .where(Ball.match_id == match_id, Ball.innings == body.innings, Ball.over_number == body.over)
        )
    ).scalar()
    if body.innings < sim.inn or started:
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

    allowed_rate = await hub.check_rate_limit(user.id, limit=5, window_seconds=10)
    if not allowed_rate:
        raise HTTPException(status_code=429, detail="Rate limit: 5 messages per 10 seconds")

    ok, reason = await moderate_chat(body.text)
    if not ok:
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
        await db.execute(select(ChatMessage).where(ChatMessage.match_id == match_id).order_by(ChatMessage.id.desc()).limit(50))
    ).scalars().all()
    return {
        "messages": [
            {"id": m.id, "name": m.name, "text": m.text, "at": m.created_at.isoformat()}
            for m in reversed(rows)
        ]
    }


# ---------- ask the match ----------
@app.post("/api/matches/{match_id}/ask")
async def ask_match(match_id: str, body: AskBody, db: AsyncSession = Depends(get_db)):
    if match_id != "demo":
        raise HTTPException(status_code=404, detail="Unknown match")
    fact_sheet = await _load_match_fact_sheet(db, match_id)
    answer = await answer_match_question(body.question, fact_sheet)
    return {"answer": answer}


# ---------- push subscription (bonus) ----------
@app.post("/api/push/subscribe", status_code=201)
async def subscribe_push(body: PushSubscribeBody, db: AsyncSession = Depends(get_db)):
    endpoint = str(body.subscription.get("endpoint", "")).strip()
    if not endpoint:
        raise HTTPException(status_code=422, detail="Subscription endpoint is required")
    existing = (await db.execute(select(PushSubscription).where(PushSubscription.endpoint == endpoint))).scalar_one_or_none()
    if not existing:
        db.add(
            PushSubscription(
                match_id=body.matchId,
                endpoint=endpoint,
                subscription_json=json.dumps(body.subscription),
            )
        )
        await db.commit()
    return {"ok": True}


# ---------- admin simulator controls ----------
@app.post("/api/matches/{match_id}/simulate")
async def control_simulator(match_id: str, body: SimCmd = SimCmd(), _admin: User = Depends(require_admin)):
    if match_id != "demo":
        raise HTTPException(status_code=404, detail="Unknown match")
    if body.action == "start":
        sim.start()
        return {"running": bool(sim.task), "seq": sim.seq, "clients": len(hub.subs["demo"])}
    if body.action == "stop":
        sim.stop()
        return {"running": bool(sim.task), "seq": sim.seq, "clients": len(hub.subs["demo"])}
    if body.action == "step":
        ball = await sim.step()
        return {"running": bool(sim.task), "seq": sim.seq, "clients": len(hub.subs["demo"]), "ball": ball}
    raise HTTPException(status_code=422, detail="action must be start, stop, or step")


# ---------- static SPA mount (Docker / single-service production) ----------
_static_dir = pathlib.Path(__file__).resolve().parent.parent / "static"
if _static_dir.exists():
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=_static_dir, html=True), name="web")
