import os

os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-that-is-at-least-32-characters")
os.environ.setdefault("ADMIN_EMAIL", "admin@test.io")
os.environ.setdefault("ADMIN_PASSWORD", "AdminPass123!")

import pytest
from fastapi.testclient import TestClient

from app.hub import MatchHub
from app.main import app


class FakeOwnerRedis:
    def __init__(self):
        self.values = {}

    async def eval(self, script, numkeys, key, *args):
        owner = str(args[0])
        if "redis.call('DEL'" in script:
            if self.values.get(key) == owner:
                del self.values[key]
                return 1
            return 0
        if "if redis.call('GET'" in script or "if redis.call('GET')" in script:
            current = self.values.get(key)
            if "PEXPIRE" in script and "return redis.call('DEL')" not in script:
                if current == owner:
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
                self.values[key] = owner
                return 1
            if current == owner:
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


def test_admin_control_requires_admin_and_reaches_hub(monkeypatch):
    async def fake_control(action):
        return {"ok": True, "running": action != "stop", "seq": 42}

    monkeypatch.setattr("app.main.hub.execute_simulator_control", fake_control)
    with TestClient(app) as client:
        fan_signup = client.post(
            "/api/auth/signup",
            json={"email": "distributed_fan@x.io", "password": "Password123!", "name": "Fan"},
        )
        fan_token = fan_signup.json()["token"]
        fan_headers = {"Authorization": f"Bearer {fan_token}"}
        assert client.post(
            "/api/matches/demo/simulate",
            json={"action": "step"},
            headers=fan_headers,
        ).status_code == 403
