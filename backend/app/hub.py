"""WebSocket fan-out hub with optional Redis Pub/Sub, distributed leader lock, and rate limiting."""
import asyncio
import collections
import json
import logging
import time
import uuid
from typing import Any

from app.config import INSTANCE_ID, REDIS_URL

logger = logging.getLogger("krikbuzz.hub")


class MatchHub:
    def __init__(self) -> None:
        self.subs: dict[str, set[asyncio.Queue]] = collections.defaultdict(set)
        self.redis: Any = None
        self._listener_task: asyncio.Task | None = None
        self._control_listener_task: asyncio.Task | None = None
        self._control_handler: Any = None
        self._fencing_floor_provider: Any = None
        self._redis_configured = bool(REDIS_URL)
        self._local_hits: dict[int, collections.deque] = collections.defaultdict(collections.deque)
        self._named_hits: dict[str, collections.deque] = collections.defaultdict(collections.deque)
        self._scoreboard_cache: dict[str, tuple[int, dict]] = {}

    async def start(self) -> None:
        if not REDIS_URL:
            return
        try:
            import redis.asyncio as aioredis

            self.redis = aioredis.from_url(REDIS_URL, decode_responses=True)
            await self.redis.ping()
            self._listener_task = asyncio.create_task(self._redis_listener())
            self._control_listener_task = asyncio.create_task(self._redis_control_listener())
            logger.info("Connected to Redis Pub/Sub at %s (instance=%s)", REDIS_URL, INSTANCE_ID)
        except Exception as exc:
            logger.warning("Redis unavailable (%s); falling back to in-process hub", exc)
            self.redis = None

    async def stop(self) -> None:
        if self._listener_task:
            self._listener_task.cancel()
            try:
                await self._listener_task
            except asyncio.CancelledError:
                pass
            self._listener_task = None
        if self._control_listener_task:
            self._control_listener_task.cancel()
            try:
                await self._control_listener_task
            except asyncio.CancelledError:
                pass
            self._control_listener_task = None
        if self.redis:
            try:
                await self.redis.aclose()
            except Exception:
                pass
            self.redis = None

    def subscribe(self, match_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=2048)
        self.subs[match_id].add(q)
        return q

    def unsubscribe(self, match_id: str, q: asyncio.Queue) -> None:
        self.subs[match_id].discard(q)

    def _local_fanout(self, match_id: str, msg: dict) -> None:
        if msg.get("type") == "ball" and "scoreboard" in msg:
            self._scoreboard_cache[match_id] = (msg["seq"], msg["scoreboard"])
        for q in list(self.subs[match_id]):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                # Signal slow/stalled consumer to disconnect & reconnect cleanly with since=<last_sent>
                self.subs[match_id].discard(q)
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    q.put_nowait(None)
                except asyncio.QueueFull:
                    pass

    async def publish(self, match_id: str, msg: dict) -> None:
        if msg.get("type") == "ball" and "scoreboard" in msg:
            self._scoreboard_cache[match_id] = (msg["seq"], msg["scoreboard"])

        if self.redis:
            try:
                await self.redis.publish(f"krikbuzz:match:{match_id}", json.dumps(msg))
                return
            except Exception as exc:
                logger.warning("Redis publish failed (%s); using local fan-out", exc)
        self._local_fanout(match_id, msg)

    async def _redis_listener(self) -> None:
        pubsub = self.redis.pubsub()
        await pubsub.psubscribe("krikbuzz:match:*")
        try:
            async for raw in pubsub.listen():
                if raw.get("type") != "pmessage":
                    continue
                channel = raw.get("channel", "")
                match_id = channel.rsplit(":", 1)[-1]
                try:
                    msg = json.loads(raw["data"])
                except Exception:
                    continue
                self._local_fanout(match_id, msg)
        except asyncio.CancelledError:
            await pubsub.punsubscribe("krikbuzz:match:*")
            await pubsub.aclose()
            raise

    def set_control_handler(self, handler: Any) -> None:
        self._control_handler = handler

    def set_fencing_floor_provider(self, provider: Any) -> None:
        self._fencing_floor_provider = provider

    async def read_fencing_floor(self) -> int:
        if not self._fencing_floor_provider:
            return 0
        try:
            floor = await self._fencing_floor_provider()
            return max(0, int(floor))
        except (TypeError, ValueError, RuntimeError):
            logger.warning("Could not read persisted simulator fencing floor")
            return 0

    async def acquire_start_leadership(self, ttl_seconds: int = 15) -> bool:
        if await self.is_leader():
            return True
        return await self.acquire_leader_lock(
            ttl_seconds=ttl_seconds,
            fencing_floor=await self.read_fencing_floor(),
        )

    async def acquire_leader_lock(self, ttl_seconds: int = 10, fencing_floor: int = 0) -> bool:
        """Atomically acquire or renew a match simulator leader lock owned by this instance."""
        if not self.redis:
            return not self._redis_configured
        key = "krikbuzz:sim:leader"
        ttl_ms = max(1000, ttl_seconds * 1000)
        script = """
        local current = redis.call('GET', KEYS[1])
        local owner_prefix = ARGV[1] .. ':'
        local fencing_floor = tonumber(ARGV[3]) or 0
        local counter = tonumber(redis.call('GET', KEYS[2])) or 0
        if counter < fencing_floor then
            redis.call('SET', KEYS[2], fencing_floor)
        end
        if not current then
            local token = redis.call('INCR', KEYS[2])
            redis.call('SET', KEYS[1], owner_prefix .. token, 'PX', ARGV[2])
            return 1
        elseif string.sub(current, 1, string.len(owner_prefix)) == owner_prefix then
            redis.call('PEXPIRE', KEYS[1], ARGV[2])
            return 1
        end
        return 0
        """
        try:
            return bool(await self.redis.eval(
                script,
                2,
                key,
                "krikbuzz:sim:fencing",
                INSTANCE_ID,
                ttl_ms,
                max(0, fencing_floor),
            ))
        except Exception as exc:
            logger.warning("Redis leader acquire failed; refusing to run simulator: %s", exc)
            return False

    async def renew_leader_lock(self, ttl_seconds: int = 10) -> bool:
        if not self.redis:
            return not self._redis_configured
        key = "krikbuzz:sim:leader"
        script = """
        local current = redis.call('GET', KEYS[1])
        local owner_prefix = ARGV[1] .. ':'
        if current and string.sub(current, 1, string.len(owner_prefix)) == owner_prefix then
            redis.call('PEXPIRE', KEYS[1], ARGV[2])
            return 1
        end
        return 0
        """
        try:
            return bool(await self.redis.eval(script, 1, key, INSTANCE_ID, max(1000, ttl_seconds * 1000)))
        except Exception:
            return False

    async def is_leader(self) -> bool:
        if not self.redis:
            return not self._redis_configured
        try:
            current = await self.redis.get("krikbuzz:sim:leader")
            return bool(current and str(current).startswith(f"{INSTANCE_ID}:"))
        except Exception:
            return False

    async def get_fencing_token(self) -> int | None:
        if not self.redis:
            return None
        try:
            current = await self.redis.get("krikbuzz:sim:leader")
            if not current:
                return None
            owner, sep, token = str(current).partition(":")
            if sep and owner == INSTANCE_ID:
                return int(token)
        except (TypeError, ValueError):
            pass
        return None

    async def release_leader_lock(self) -> bool:
        if not self.redis:
            return True
        script = """
        local current = redis.call('GET', KEYS[1])
        local owner_prefix = ARGV[1] .. ':'
        if current and string.sub(current, 1, string.len(owner_prefix)) == owner_prefix then
            return redis.call('DEL', KEYS[1])
        end
        return 0
        """
        try:
            return bool(await self.redis.eval(script, 1, "krikbuzz:sim:leader", INSTANCE_ID))
        except Exception:
            return False

    async def set_sim_running(self, running: bool) -> bool:
        if not self.redis:
            return not self._redis_configured
        try:
            await self.redis.set("krikbuzz:sim:running", "1" if running else "0")
            return True
        except Exception:
            return False

    async def is_sim_running(self) -> bool:
        if not self.redis:
            return not self._redis_configured
        try:
            return (await self.redis.get("krikbuzz:sim:running")) == "1"
        except Exception:
            return False

    async def execute_simulator_control(self, action: str) -> dict:
        if not self.redis:
            if self._redis_configured:
                raise RuntimeError("Redis is required for distributed simulator control")
            if not self._control_handler:
                raise RuntimeError("Simulator control handler is unavailable")
            return await self._control_handler(action)

        request_id = uuid.uuid4().hex
        response_key = f"krikbuzz:sim:control-response:{request_id}"
        try:
            await self.redis.publish(
                "krikbuzz:sim:control",
                json.dumps({"requestId": request_id, "action": action}),
            )
        except Exception as exc:
            raise RuntimeError(f"Redis simulator control unavailable: {exc}") from exc

        for _ in range(250):
            raw = await self.redis.get(response_key)
            if raw:
                return json.loads(raw)
            await asyncio.sleep(0.02)
        raise TimeoutError("Current simulator leader did not respond")

    async def _redis_control_listener(self) -> None:
        pubsub = self.redis.pubsub()
        await pubsub.subscribe("krikbuzz:sim:control")
        try:
            async for raw in pubsub.listen():
                if raw.get("type") != "message":
                    continue
                try:
                    command = json.loads(raw["data"])
                    action = command["action"]
                    request_id = command["requestId"]
                except (KeyError, TypeError, json.JSONDecodeError):
                    continue

                response: dict
                if action == "start":
                    owns_leadership = await self.acquire_start_leadership(ttl_seconds=15)
                    if not owns_leadership:
                        continue
                    if not await self.set_sim_running(True):
                        response = {"ok": False, "error": "Could not persist simulator state"}
                    elif self._control_handler:
                        response = await self._control_handler("start")
                    else:
                        response = {"ok": False, "error": "Simulator control handler unavailable"}
                elif await self.is_leader():
                    if action == "stop":
                        await self.set_sim_running(False)
                        if self._control_handler:
                            response = await self._control_handler("stop")
                        else:
                            response = {"ok": False, "error": "Simulator control handler unavailable"}
                        await self.release_leader_lock()
                    elif action == "step":
                        if self._control_handler:
                            response = await self._control_handler("step")
                        else:
                            response = {"ok": False, "error": "Simulator control handler unavailable"}
                    else:
                        response = {"ok": False, "error": "Invalid simulator action"}
                else:
                    continue

                await self.redis.set(
                    f"krikbuzz:sim:control-response:{request_id}",
                    json.dumps(response),
                    ex=5,
                )
        except asyncio.CancelledError:
            await pubsub.unsubscribe("krikbuzz:sim:control")
            await pubsub.aclose()
            raise

    async def check_rate_limit(self, user_id: int, limit: int = 5, window_seconds: int = 10) -> bool:
        """Return True if allowed, False if rate-limited."""
        if self.redis:
            try:
                now_ms = int(time.time() * 1000)
                cutoff = now_ms - window_seconds * 1000
                key = f"krikbuzz:rl:chat:{user_id}"
                script = """
                redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[2])
                local count = redis.call('ZCARD', KEYS[1])
                if count >= tonumber(ARGV[3]) then
                    return 0
                end
                redis.call('ZADD', KEYS[1], ARGV[1], ARGV[4])
                redis.call('EXPIRE', KEYS[1], ARGV[5])
                return 1
                """
                member = f"{now_ms}:{time.monotonic_ns()}"
                allowed = await self.redis.eval(
                    script,
                    1,
                    key,
                    now_ms,
                    cutoff,
                    limit,
                    member,
                    window_seconds + 2,
                )
                return bool(allowed)
            except Exception:
                pass

        now = time.monotonic()
        hits = self._local_hits[user_id]
        while hits and now - hits[0] > window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True

    async def check_named_limit(self, name: str, limit: int, window_seconds: int) -> bool:
        if self.redis:
            try:
                now_ms = int(time.time() * 1000)
                cutoff = now_ms - window_seconds * 1000
                key = f"krikbuzz:rl:named:{name}"
                script = """
                redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[2])
                local count = redis.call('ZCARD', KEYS[1])
                if count >= tonumber(ARGV[3]) then
                    return 0
                end
                redis.call('ZADD', KEYS[1], ARGV[1], ARGV[4])
                redis.call('EXPIRE', KEYS[1], ARGV[5])
                return 1
                """
                member = f"{now_ms}:{time.monotonic_ns()}"
                allowed = await self.redis.eval(
                    script,
                    1,
                    key,
                    now_ms,
                    cutoff,
                    limit,
                    member,
                    window_seconds + 2,
                )
                return bool(allowed)
            except Exception:
                pass

        now = time.monotonic()
        hits = self._named_hits[name]
        while hits and now - hits[0] > window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True

    async def check_login_limit(self, email: str) -> tuple[bool, int]:
        key = f"krikbuzz:login:{email.lower().strip()}"
        now_ms = int(time.time() * 1000)
        window_ms = 15 * 60 * 1000
        cutoff = now_ms - window_ms
        limit = 5
        if self.redis:
            try:
                script = """
                redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[2])
                local count = redis.call('ZCARD', KEYS[1])
                if count >= tonumber(ARGV[3]) then
                    return {0, 900}
                end
                return {1, tonumber(ARGV[3]) - count}
                """
                result = await self.redis.eval(script, 1, key, now_ms, cutoff, limit)
                allowed = bool(result[0])
                remaining = int(result[1])
                return allowed, remaining
            except Exception:
                pass

        now = time.monotonic()
        if not hasattr(self, "_login_hits"):
            self._login_hits = collections.defaultdict(collections.deque)
        hits = self._login_hits[email.lower().strip()]
        while hits and now - hits[0] > 15 * 60:
            hits.popleft()
        if len(hits) >= limit:
            return False, 15 * 60
        return True, limit - len(hits)

    async def record_login_failure(self, email: str) -> None:
        key = f"krikbuzz:login:{email.lower().strip()}"
        now_ms = int(time.time() * 1000)
        if self.redis:
            try:
                pipe = self.redis.pipeline()
                pipe.zadd(key, {f"{now_ms}:{time.monotonic_ns()}": now_ms})
                pipe.expire(key, 15 * 60)
                await pipe.execute()
                return
            except Exception:
                pass
        if not hasattr(self, "_login_hits"):
            self._login_hits = collections.defaultdict(collections.deque)
        self._login_hits[email.lower().strip()].append(time.monotonic())

    async def clear_login_failures(self, email: str) -> None:
        key = f"krikbuzz:login:{email.lower().strip()}"
        if self.redis:
            try:
                await self.redis.delete(key)
            except Exception:
                pass
        if hasattr(self, "_login_hits"):
            self._login_hits.pop(email.lower().strip(), None)

    def get_cached_scoreboard(self, match_id: str, expected_seq: int | None = None) -> dict | None:
        entry = self._scoreboard_cache.get(match_id)
        if not entry:
            return None
        seq, data = entry
        if expected_seq is not None and seq != expected_seq:
            return None
        return data

    def set_cached_scoreboard(self, match_id: str, seq: int, data: dict) -> None:
        self._scoreboard_cache[match_id] = (seq, data)

    def clear_cache(self, match_id: str) -> None:
        self._scoreboard_cache.pop(match_id, None)


hub = MatchHub()
