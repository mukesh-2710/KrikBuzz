import os

os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-that-is-at-least-32-characters")
os.environ.setdefault("ADMIN_EMAIL", "admin@test.io")
os.environ.setdefault("ADMIN_PASSWORD", "AdminPass123!")

import pytest
import asyncio
import uuid
from fastapi.testclient import TestClient

from app.hub import MatchHub
from app.main import app
from app.main import start_simulator_for_lifespan
from app.simulator import BallSimulator, fencing_token_allows_commit
from app.db import MatchState, SessionLocal
from sqlalchemy import select


class FakeOwnerRedis:
    def __init__(self):
        self.values = {}

    async def eval(self, script, numkeys, key, *args):
        owner = str(args[1]) if numkeys == 2 else str(args[0])
        if numkeys == 2:
            current = self.values.get(key)
            if current is None:
                self.values[key] = f"{owner}:1"
                return 1
            if str(current).startswith(owner + ":"):
                return 1
            return 0
        if "INCR" in script:
            current = self.values.get(key)
            if current is None:
                self.values[key] = f"{owner}:1"
                return 1
            if str(current).startswith(owner + ":"):
                return 1
            return 0
        if "PEXPIRE" in script:
            current = self.values.get(key)
            if current and str(current).startswith(owner + ":"):
                return 1
            return 0
        if "redis.call('DEL'" in script:
            current = self.values.get(key)
            if current and str(current).startswith(owner + ":"):
                del self.values[key]
                return 1
            return 0
        if "if redis.call('GET'" in script or "if redis.call('GET')" in script:
            current = self.values.get(key)
            if "PEXPIRE" in script and "return redis.call('DEL')" not in script:
                if current and str(current).startswith(owner + ":"):
                    return 1
                return 0
            if "return redis.call('DEL')" in script:
                if current == owner:
                    del self.values[key]
                    return 1
                return 0
        if "not current" in script:
            current = self.values.get(key)
            if current is None:
                self.values[key] = f"{owner}:1"
                return 1
            if str(current).startswith(owner + ":"):
                return 1
            return 0
        return 0

    async def get(self, key):
        return self.values.get(key)

    async def set(self, key, value, *args, **kwargs):
        self.values[key] = value
        return True


@pytest.mark.asyncio
async def test_configured_redis_outage_fails_closed():
    hub = MatchHub()
    hub._redis_configured = True
    hub.redis = None
    assert await hub.acquire_leader_lock() is False
    assert await hub.renew_leader_lock() is False
    assert await hub.is_leader() is False
    assert await hub.is_sim_running() is False
    with pytest.raises(RuntimeError, match="Redis is required"):
        await hub.execute_simulator_control("step")


@pytest.mark.asyncio
async def test_local_hub_without_redis_keeps_single_process_control():
    hub = MatchHub()
    hub._redis_configured = False
    hub.redis = None
    assert await hub.acquire_leader_lock() is True
    assert await hub.renew_leader_lock() is True
    assert await hub.is_leader() is True
    assert await hub.is_sim_running() is True

    calls = []

    async def handler(action):
        calls.append(action)
        return {"ok": True, "running": action == "start", "seq": 1}

    hub.set_control_handler(handler)
    local_result = await hub.execute_simulator_control("start")
    assert local_result["ok"] is True


@pytest.mark.asyncio
async def test_owner_checked_redis_leader_operations():
    hub = MatchHub()
    hub.redis = FakeOwnerRedis()
    hub._redis_configured = True

    assert await hub.acquire_leader_lock() is True
    assert await hub.renew_leader_lock() is True
    assert await hub.is_leader() is True
    assert await hub.release_leader_lock() is True
    assert await hub.is_leader() is False


@pytest.mark.asyncio
async def test_admin_start_reads_persisted_fencing_floor(monkeypatch):
    hub = MatchHub()
    hub._redis_configured = True

    async def floor_provider():
        return 999

    hub.set_fencing_floor_provider(floor_provider)
    assert await hub.read_fencing_floor() == 999

    captured = {}

    async def is_leader():
        return False

    async def acquire_leader_lock(ttl_seconds=10, fencing_floor=0):
        captured["ttl_seconds"] = ttl_seconds
        captured["fencing_floor"] = fencing_floor
        return True

    monkeypatch.setattr(hub, "acquire_leader_lock", acquire_leader_lock)
    monkeypatch.setattr(hub, "is_leader", is_leader)

    assert await hub.acquire_start_leadership(ttl_seconds=15) is True
    assert captured == {"ttl_seconds": 15, "fencing_floor": 999}


def test_admin_control_requires_admin_and_reaches_hub(monkeypatch):
    async def fake_control(action):
        return {"ok": True, "running": action != "stop", "seq": 42}

    monkeypatch.setattr("app.main.hub.execute_simulator_control", fake_control)
    with TestClient(app) as client:
        fan_signup = client.post(
            "/api/auth/signup",
            json={"email": f"distributed_fan_{uuid.uuid4().hex}@x.io", "password": "Password123!", "name": "Fan"},
        )
        assert fan_signup.status_code == 201
        fan_token = fan_signup.json()["token"]
        fan_headers = {"Authorization": f"Bearer {fan_token}"}
        assert client.post(
            "/api/matches/demo/simulate",
            json={"action": "step"},
            headers=fan_headers,
        ).status_code == 403

        admin = client.post(
            "/api/auth/login",
            json={"email": os.environ["ADMIN_EMAIL"], "password": os.environ["ADMIN_PASSWORD"]},
        ).json()
        admin_headers = {"Authorization": f"Bearer {admin['token']}"}
        response = client.post(
            "/api/matches/demo/simulate",
            json={"action": "step"},
            headers=admin_headers,
        )
        assert response.status_code == 200
        assert response.json()["seq"] == 42


@pytest.mark.asyncio
async def test_redis_startup_outage_does_not_start_local_simulator(monkeypatch):
    from app.main import hub, sim

    monkeypatch.setattr(hub, "_redis_configured", True)
    monkeypatch.setattr(hub, "redis", None)
    monkeypatch.setattr("app.main.SIM_AUTOSTART", True)

    started = False

    def start_local():
        nonlocal started
        started = True

    async def set_running(_running):
        return True

    monkeypatch.setattr(sim, "start", start_local)
    monkeypatch.setattr(hub, "set_sim_running", set_running)

    await start_simulator_for_lifespan()
    assert started is False


@pytest.mark.asyncio
async def test_simulator_loop_acquires_leadership_only_once(monkeypatch):
    from app.main import hub

    sim = BallSimulator(seed=11)
    acquire_count = 0

    async def acquire(ttl_seconds=10, fencing_floor=0):
        nonlocal acquire_count
        acquire_count += 1
        return True

    async def running():
        return True

    async def leader():
        return True

    async def step():
        return {"seq": 1}

    async def stop_after_one(_seconds):
        raise asyncio.CancelledError

    monkeypatch.setattr(hub, "acquire_leader_lock", acquire)
    monkeypatch.setattr(hub, "is_sim_running", running)
    monkeypatch.setattr(hub, "is_leader", leader)
    monkeypatch.setattr(sim, "step", step)
    monkeypatch.setattr("app.simulator.asyncio.sleep", stop_after_one)

    with pytest.raises(asyncio.CancelledError):
        await sim.loop()
    assert acquire_count == 1


def test_fencing_token_comparison_boundaries():
    assert fencing_token_allows_commit(None, 1000) is True
    assert fencing_token_allows_commit(999, 998) is False
    assert fencing_token_allows_commit(999, 999) is True
    assert fencing_token_allows_commit(999, 1000) is True


@pytest.mark.asyncio
async def test_stale_fencing_token_rejects_ball_commit(monkeypatch):
    from app.main import hub

    async with SessionLocal() as db:
        state = (
            await db.execute(select(MatchState).where(MatchState.match_id == "demo"))
        ).scalar_one_or_none()
        if state is None:
            state = MatchState(match_id="demo", seq=0, fencing_token=999)
            db.add(state)
        else:
            state.fencing_token = 999
            state.leader_instance = "new-leader"
        await db.commit()

    async def leader():
        return True

    async def token():
        return 998

    monkeypatch.setattr(hub, "redis", object())
    monkeypatch.setattr(hub, "is_leader", leader)
    monkeypatch.setattr(hub, "get_fencing_token", token)

    sim = BallSimulator(seed=17)
    await sim.restore_from_db()
    with pytest.raises(RuntimeError, match="Stale simulator leader"):
        await sim.step()


@pytest.mark.asyncio
async def test_higher_fencing_token_advances_for_legitimate_takeover(monkeypatch):
    from app.main import hub

    async with SessionLocal() as db:
        state = (
            await db.execute(select(MatchState).where(MatchState.match_id == "demo"))
        ).scalar_one_or_none()
        if state is None:
            state = MatchState(match_id="demo", seq=0, fencing_token=999)
            db.add(state)
        else:
            state.fencing_token = 999
            state.leader_instance = "old-leader"
        await db.commit()

    async def leader():
        return True

    async def token():
        return 1000

    monkeypatch.setattr(hub, "redis", object())
    monkeypatch.setattr(hub, "is_leader", leader)
    monkeypatch.setattr(hub, "get_fencing_token", token)

    sim = BallSimulator(seed=23)
    await sim.restore_from_db()
    payload = await sim.step()
    assert payload["seq"] == sim.seq

    async with SessionLocal() as db:
        state = await db.get(MatchState, "demo")
        assert state is not None
        assert state.fencing_token == 1000
