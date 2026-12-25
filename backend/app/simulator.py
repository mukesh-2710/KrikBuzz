"""Always-live cricket ball simulator with DB state recovery, prediction scoring, and innings summaries."""
import asyncio
import json
import logging
import random
from sqlalchemy import func, select

from app.ai import generate_commentary, generate_innings_summary
from app.config import INSTANCE_ID, SIM_INTERVAL, SIM_SEED
from app.db import Ball, InningsSummary, MatchState, Prediction, SessionLocal
from app.hub import hub
from app.scoreboard import ball_to_dict, compute_over_summary, compute_scoreboard

logger = logging.getLogger("krikbuzz.sim")

TEAMS = (
    ["Rohit", "Ishan", "Suryakumar", "Tilak", "Hardik", "David", "Shepherd", "Chawla", "Coetzee", "Bumrah", "Madhwal"],
    ["Rutu", "Conway", "Rahane", "Dube", "Jadeja", "Dhoni", "Moeen", "Deepak", "Pathirana", "Theekshana", "Tushar"],
)
OUTCOMES = [
    ("0", 30), ("1", 28), ("2", 8), ("3", 1), ("4", 12), ("6", 6),
    ("W", 5), ("wd", 4), ("nb", 2), ("bye", 1), ("lb", 2),
]
BUCKETS = ["0-5", "6-10", "11+"]


def score_bucket(runs: int) -> int:
    if runs <= 5:
        return 0
    if runs <= 10:
        return 1
    return 2


def fencing_token_allows_commit(persisted_token: int | None, proposed_token: int) -> bool:
    """Return whether a leader may write: persisted state may be advanced, but never rolled back."""
    return persisted_token is None or proposed_token >= persisted_token


async def score_over(match_id: str, innings: int, over_number: int) -> None:
    async with SessionLocal() as db:
        runs = (
            await db.execute(
                select(func.sum(Ball.total)).where(
                    Ball.match_id == match_id,
                    Ball.innings == innings,
                    Ball.over_number == over_number,
                )
            )
        ).scalar() or 0
        preds = (
            await db.execute(
                select(Prediction).where(
                    Prediction.match_id == match_id,
                    Prediction.innings == innings,
                    Prediction.over_number == over_number,
                    Prediction.points.is_(None),
                )
            )
        ).scalars().all()
        if not preds:
            return
        actual_idx = score_bucket(int(runs))
        for p in preds:
            diff = abs(BUCKETS.index(p.bucket) - actual_idx)
            p.points = 10 if diff == 0 else (3 if diff == 1 else 0)
        await db.commit()
    await hub.publish(match_id, {"type": "leaderboard"})


async def _comment_task(ball_id: int, scoreboard_snapshot: dict) -> None:
    try:
        async with SessionLocal() as db:
            b = await db.get(Ball, ball_id)
            if b and not b.commentary:
                b.commentary = await generate_commentary(b, scoreboard_snapshot)
                await db.commit()
                await hub.publish(b.match_id, {"type": "commentary", "seq": b.seq, "text": b.commentary})
    except Exception as exc:
        logger.warning("Commentary task failed for ball %s: %s", ball_id, exc)


async def _innings_summary_task(match_id: str, innings: int, prev_runs: int | None) -> None:
    try:
        async with SessionLocal() as db:
            existing = (
                await db.execute(
                    select(InningsSummary).where(InningsSummary.match_id == match_id, InningsSummary.innings == innings)
                )
            ).scalar_one_or_none()
            if existing:
                return
            balls = (
                await db.execute(
                    select(Ball).where(Ball.match_id == match_id, Ball.innings == innings).order_by(Ball.seq)
                )
            ).scalars().all()
            if not balls:
                return
            fact_sheet = compute_scoreboard(balls, innings, prev_runs)
            highlights = await generate_innings_summary(fact_sheet)
            summary = InningsSummary(
                match_id=match_id,
                innings=innings,
                score_text=f"{fact_sheet['runs']}/{fact_sheet['wickets']} ({fact_sheet['overs']} ov)",
                highlights_json=json.dumps(highlights),
            )
            db.add(summary)
            await db.commit()
        await hub.publish(
            match_id,
            {
                "type": "innings_summary",
                "innings": innings,
                "battingTeam": fact_sheet["battingTeam"],
                "score": summary.score_text,
                "highlights": highlights,
            },
        )
    except Exception as exc:
        logger.warning("Innings summary task failed for innings %s: %s", innings, exc)


class BallSimulator:
    def __init__(self, seed: int | None = None) -> None:
        self.rng = random.Random(seed)
        self.seq = 0
        self.task: asyncio.Task | None = None
        self.inn = 0
        self.prev = 0
        self.target: int | None = None
        self.bt: list[str] = TEAMS[0]
        self.bw: list[str] = TEAMS[1]
        self.runs = 0
        self.wk = 0
        self.lb = 0
        self.ob = 0
        self.over = 1
        self.st = 0
        self.nn = 1
        self.nx = 2
        self._step_lock = asyncio.Lock()
        self._restored_for_leadership = False
        self.interval = SIM_INTERVAL
        self.new_innings()

    def new_innings(self) -> None:
        self.inn += 1
        self.bt = TEAMS[(self.inn - 1) % 2]
        self.bw = TEAMS[self.inn % 2]
        self.runs = 0
        self.wk = 0
        self.lb = 0
        self.ob = 0
        self.over = 1
        self.st, self.nn, self.nx = 0, 1, 2
        self.target = None if self.inn % 2 else self.prev + 1

    async def restore_from_db(self) -> None:
        """Recover exact simulator seq/innings/over/batter state after a restart."""
        async with SessionLocal() as db:
            max_seq = (await db.execute(select(func.max(Ball.seq)).where(Ball.match_id == "demo"))).scalar() or 0
            self.seq = int(max_seq)
            max_inn = (await db.execute(select(func.max(Ball.innings)).where(Ball.match_id == "demo"))).scalar()
            if not max_inn:
                self.inn = 0
                self.prev = 0
                self.new_innings()
                return

            self.inn = int(max_inn)
            if self.inn % 2 == 0:
                prev_total = (
                    await db.execute(
                        select(func.sum(Ball.total)).where(Ball.match_id == "demo", Ball.innings == self.inn - 1)
                    )
                ).scalar() or 0
                self.prev = int(prev_total)
                self.target = self.prev + 1
            else:
                self.prev = 0
                self.target = None

            self.bt = TEAMS[(self.inn - 1) % 2]
            self.bw = TEAMS[self.inn % 2]
            self.runs = 0
            self.wk = 0
            self.lb = 0
            self.ob = 0
            self.over = 1
            self.st, self.nn, self.nx = 0, 1, 2

            balls = (
                await db.execute(
                    select(Ball).where(Ball.match_id == "demo", Ball.innings == self.inn).order_by(Ball.seq)
                )
            ).scalars().all()
            ended = False
            for b in balls:
                self.runs += b.total
                if b.legal:
                    self.lb += 1
                    self.ob += 1
                run = 0 if b.kind == "wd" else b.extras if b.kind in ("bye", "lb") else b.bat_runs
                if run % 2:
                    self.st, self.nn = self.nn, self.st
                if b.wicket:
                    self.wk += 1
                    if self.wk < 10:
                        self.st = self.nx
                        self.nx += 1
                if self.ob == 6:
                    self.st, self.nn = self.nn, self.st
                    self.over += 1
                    self.ob = 0
                ended = self.wk >= 10 or self.over > 20 or (self.target is not None and self.runs >= self.target)

            if ended:
                self.prev = self.runs
                self.new_innings()

    async def get_fencing_floor(self) -> int:
        async with SessionLocal() as db:
            state = await db.get(MatchState, "demo")
            return int(state.fencing_token or 0) if state else 0

    def roll(self) -> str:
        x = self.rng.random() * 99
        for outcome, weight in OUTCOMES:
            x -= weight
            if x < 0:
                return outcome
        return "0"

    def apply(self, outcome: str) -> tuple[dict, bool, bool]:
        bat = 0
        extras = 0
        kind = "ok"
        wicket = False
        if outcome == "W":
            wicket = True
        elif outcome == "wd":
            kind, extras = "wd", 1
        elif outcome == "nb":
            kind, extras, bat = "nb", 1, self.rng.choice([0, 1, 4, 6])
        elif outcome in ("bye", "lb"):
            kind, extras = outcome, 1 + int(self.rng.random() < 0.2)
        else:
            bat = int(outcome)

        legal = kind in ("ok", "bye", "lb")
        total = bat + extras
        batter = self.bt[self.st]
        bowler = self.bw[5 + (self.over - 1) % 5]

        self.runs += total
        if legal:
            self.lb += 1
            self.ob += 1

        ball = {
            "innings": self.inn,
            "over_number": self.over,
            "ball_in_over": self.ob,
            "batter": batter,
            "bowler": bowler,
            "kind": kind,
            "bat_runs": bat,
            "extras": extras,
            "total": total,
            "wicket": wicket,
            "legal": legal,
        }

        strike_runs = 0 if kind == "wd" else (extras if kind in ("bye", "lb") else bat)
        if strike_runs % 2:
            self.st, self.nn = self.nn, self.st
        if wicket:
            self.wk += 1
            if self.wk < 10:
                self.st = self.nx
                self.nx += 1

        over_done = self.ob == 6
        if over_done:
            self.st, self.nn = self.nn, self.st
            self.over += 1
            self.ob = 0

        innings_end = self.wk >= 10 or self.over > 20 or (self.target is not None and self.runs >= self.target)
        return ball, over_done, innings_end

    async def step(self) -> dict:
        async with self._step_lock:
            if hub.redis and not await hub.is_leader():
                raise RuntimeError("Simulator leadership was lost before this step")

            ball_data, over_done, innings_end = self.apply(self.roll())
            current_inn = ball_data["innings"]
            prev_runs_for_inn = self.prev if current_inn % 2 == 0 else None

            async with SessionLocal() as db:
                state = (
                    await db.execute(select(MatchState).where(MatchState.match_id == "demo").with_for_update())
                ).scalar_one_or_none()
                if state is None:
                    state = MatchState(match_id="demo", seq=0, innings=current_inn, over_number=ball_data["over_number"])
                    db.add(state)
                    await db.flush()
                else:
                    state.innings = current_inn
                    state.over_number = ball_data["over_number"]

                max_seq = (
                    await db.execute(select(func.max(Ball.seq)).where(Ball.match_id == "demo"))
                ).scalar() or 0
                state.seq = max(int(state.seq), int(max_seq))

                token = await hub.get_fencing_token()
                if hub.redis:
                    if token is None:
                        await db.rollback()
                        await self.restore_from_db()
                        raise RuntimeError("Simulator fencing token unavailable")
                    if not await hub.is_leader():
                        await db.rollback()
                        await self.restore_from_db()
                        raise RuntimeError("Simulator leadership was lost before ball commit")
                    if not fencing_token_allows_commit(state.fencing_token, token):
                        await db.rollback()
                        await self.restore_from_db()
                        raise RuntimeError("Stale simulator leader rejected by fencing guard")
                    state.fencing_token = token
                    state.leader_instance = INSTANCE_ID

                state.seq += 1
                self.seq = int(state.seq)
                b = Ball(match_id="demo", seq=self.seq, **ball_data)
                db.add(b)
                await db.commit()
                inn_balls = (
                    await db.execute(
                        select(Ball).where(Ball.match_id == "demo", Ball.innings == current_inn).order_by(Ball.seq)
                    )
                ).scalars().all()
                prev_ov_summary: list[dict] = []
                if current_inn % 2 == 0:
                    prev_balls = (
                        await db.execute(
                            select(Ball).where(Ball.match_id == "demo", Ball.innings == current_inn - 1).order_by(Ball.seq)
                        )
                    ).scalars().all()
                    prev_ov_summary = compute_over_summary(prev_balls)
                sb = compute_scoreboard(inn_balls, current_inn, prev_runs_for_inn, prev_ov_summary)

            payload = ball_to_dict(b, scoreboard=sb)
            await hub.publish("demo", payload)  # Broadcast immediately before async AI commentary

            asyncio.create_task(_comment_task(b.id, sb))
            if over_done or innings_end:
                await score_over("demo", current_inn, ball_data["over_number"])
            if innings_end:
                asyncio.create_task(_innings_summary_task("demo", current_inn, prev_runs_for_inn))
                self.prev = self.runs
                self.new_innings()
            return payload

    async def loop(self) -> None:
        while True:
            try:
                owns_leadership = await hub.acquire_leader_lock(
                    ttl_seconds=max(10, int(self.interval * 4)),
                    fencing_floor=await self.get_fencing_floor(),
                )
                if owns_leadership and not await hub.is_sim_running():
                    if self._restored_for_leadership:
                        self._restored_for_leadership = False
                elif owns_leadership:
                    if not self._restored_for_leadership:
                        await self.restore_from_db()
                        self._restored_for_leadership = True
                    await self.step()
                else:
                    self._restored_for_leadership = False
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Simulator loop error: %s", exc)
            await asyncio.sleep(self.interval)

    def start(self) -> None:
        if not self.task or self.task.done():
            self.task = asyncio.create_task(self.loop())

    async def control(self, action: str) -> dict:
        if action == "start":
            if self.redis_locked():
                await hub.acquire_leader_lock(
                    ttl_seconds=max(10, int(self.interval * 4)),
                    fencing_floor=await self.get_fencing_floor(),
                )
            if not await hub.set_sim_running(True):
                return {"ok": False, "error": "Could not persist simulator state"}
            await self.restore_from_db()
            self._restored_for_leadership = True
            self.start()
            return {
                "ok": True,
                "running": bool(self.task),
                "seq": self.seq,
                "leader": await hub.is_leader(),
                "clients": len(hub.subs["demo"]),
            }
        if action == "stop":
            await hub.set_sim_running(False)
            await self.stop_async()
            await hub.release_leader_lock()
            self._restored_for_leadership = False
            return {
                "ok": True,
                "running": bool(self.task),
                "seq": self.seq,
                "leader": await hub.is_leader(),
                "clients": len(hub.subs["demo"]),
            }
        if action == "step":
            if not await hub.acquire_leader_lock(
                ttl_seconds=max(10, int(self.interval * 4)),
                fencing_floor=await self.get_fencing_floor(),
            ):
                return {"ok": False, "error": "This instance is not the active simulator leader"}
            if not self._restored_for_leadership:
                await self.restore_from_db()
                self._restored_for_leadership = True
            ball = await self.step()
            return {
                "ok": True,
                "running": bool(self.task),
                "seq": self.seq,
                "leader": await hub.is_leader(),
                "clients": len(hub.subs["demo"]),
                "ball": ball,
            }
        return {"ok": False, "error": "action must be start, stop, or step"}

    def redis_locked(self) -> bool:
        return bool(hub.redis)

    async def stop_async(self) -> None:
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
            self.task = None

    def stop(self) -> None:
        if self.task:
            self.task.cancel()
            self.task = None


sim = BallSimulator(SIM_SEED)
