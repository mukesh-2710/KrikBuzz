"""50-client concurrent WebSocket fan-out and replay latency verifier.

Usage:
    python tests/load_test.py --http http://127.0.0.1:8000 --clients 50 --admin-email admin@example.com --admin-password ReplaceWithStrongAdmin123!
"""
import argparse
import asyncio
import json
import statistics
import time
import httpx
import websockets


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((pct / 100) * (len(ordered) - 1)))))
    return ordered[index]


async def run_client(ws_url: str, since: int, target_seq: int, latencies: list[float], errors: list[str]) -> None:
    try:
        async with websockets.connect(f"{ws_url}/ws?matchId=demo&since={since}") as ws:
            seen = []
            while True:
                raw = await asyncio.wait_for(ws.recv(), timeout=8.0)
                msg = json.loads(raw)
                if msg.get("type") == "ball":
                    seq = msg["seq"]
                    seen.append(seq)
                    if seq >= target_seq:
                        latencies.append(time.perf_counter())
                        break
            if seen != sorted(set(seen)):
                errors.append(f"Out-of-order or duplicate seqs: {seen[:10]}")
    except Exception as exc:
        errors.append(str(exc))


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", default="http://127.0.0.1:8000")
    parser.add_argument("--clients", type=int, default=50)
    parser.add_argument("--admin-email", default="admin@example.com")
    parser.add_argument("--admin-password", default="ReplaceWithStrongAdmin123!")
    args = parser.parse_args()

    ws_base = args.http.replace("https://", "wss://").replace("http://", "ws://")
    async with httpx.AsyncClient(base_url=args.http, timeout=10.0, trust_env=False) as client:
        health = await client.get("/api/health")
        health.raise_for_status()

        login = await client.post("/api/auth/login", json={"email": args.admin_email, "password": args.admin_password})
        login.raise_for_status()
        token = login.json()["token"]
        await client.post(
            "/api/matches/demo/simulate",
            json={"action": "stop"},
            headers={"Authorization": f"Bearer {token}"},
        )

        matches = (await client.get("/api/matches")).json()
        head_seq = matches[0]["seq"]
        target_seq = head_seq + 1
        since = max(0, head_seq - 5)

        latencies: list[float] = []
        errors: list[str] = []
        tasks = [
            asyncio.create_task(run_client(ws_base, since, target_seq, latencies, errors))
            for _ in range(args.clients)
        ]

        await asyncio.sleep(0.5)  # allow all 50 sockets to complete replay and subscribe
        t_send = time.perf_counter()
        step = await client.post(
            "/api/matches/demo/simulate",
            json={"action": "step"},
            headers={"Authorization": f"Bearer {token}"},
        )
        step.raise_for_status()

        await asyncio.gather(*tasks)

        elapsed_ms = [round((t - t_send) * 1000, 1) for t in latencies]
        print(f"Clients: {args.clients} | Delivered: {len(elapsed_ms)} | Errors: {len(errors)}")
        if elapsed_ms:
            print(
                "Latency ms -> "
                f"p50: {percentile(elapsed_ms, 50)}, p95: {percentile(elapsed_ms, 95)}, "
                f"p99: {percentile(elapsed_ms, 99)}, max: {max(elapsed_ms)}, "
                f"median: {statistics.median(elapsed_ms)}"
            )
        if errors:
            print("Sample errors:", errors[:5])
            raise SystemExit(1)
        if max(elapsed_ms) >= 1000:
            print("FAIL: max latency exceeded 1000ms SLA")
            raise SystemExit(1)
        print("PASS: All clients received ball in < 1000ms with ordered replay.")


if __name__ == "__main__":
    asyncio.run(main())
