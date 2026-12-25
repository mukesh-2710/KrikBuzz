import os
import json
import asyncio
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./test_features.db")
os.environ.setdefault("SIM_INTERVAL", "0.05")
os.environ.setdefault("SIM_SEED", "42")
os.environ.setdefault("SIM_AUTOSTART", "0")
os.environ.setdefault("ADMIN_EMAIL", "admin@test.io")
os.environ.setdefault("ADMIN_PASSWORD", "AdminPass123!")
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-that-is-at-least-32-characters")

from app.ai import (  # noqa: E402
    answer_match_question,
    deterministic_commentary,
    generate_innings_summary,
    verify_grounded_numbers,
)
from app.config import ADMIN_EMAIL, ADMIN_PASSWORD  # noqa: E402
from app.db import Ball  # noqa: E402
from app.hub import MatchHub  # noqa: E402
from app.main import app  # noqa: E402
from app.scoreboard import compute_scoreboard  # noqa: E402
from app.simulator import BallSimulator, score_bucket, sim  # noqa: E402


def _make_ball(seq, inn=1, over=1, ball=1, batter="Rohit", bowler="Deepak", kind="ok", bat_runs=0, extras=0, wicket=False):
    legal = kind in ("ok", "bye", "lb")
    return Ball(
        id=seq,
        match_id="demo",
        seq=seq,
        innings=inn,
        over_number=over,
        ball_in_over=ball,
        batter=batter,
        bowler=bowler,
        kind=kind,
        bat_runs=bat_runs,
        extras=extras,
        total=bat_runs + extras,
        wicket=wicket,
        legal=legal,
        commentary=None,
    )


def test_scoreboard_legal_balls_and_rates():
    balls = [
        _make_ball(1, over=1, ball=1, bat_runs=4),
        _make_ball(2, over=1, ball=1, kind="wd", bat_runs=0, extras=1),  # wide does not advance legal ball
        _make_ball(3, over=1, ball=2, kind="nb", bat_runs=6, extras=1),  # no ball adds 7 total, still 1 legal ball? wait nb is illegal
        _make_ball(4, over=1, ball=2, kind="bye", bat_runs=0, extras=2),
        _make_ball(5, over=1, ball=3, bat_runs=0, wicket=True),
    ]
    board = compute_scoreboard(balls, innings=1, prev_innings_runs=None)
    assert board["runs"] == 4 + 1 + 7 + 2 + 0
    assert board["wickets"] == 1
    assert board["legalBalls"] == 3
    assert board["overs"] == "0.3"
    assert board["extras"] == 4
    assert board["runRate"] == round(14 / (3 / 6), 2)
    rohit = next(b for b in board["batters"] if b["name"] == "Rohit")
    assert rohit["runs"] == 10
    assert rohit["fours"] == 1
    assert rohit["sixes"] == 1
    assert rohit["out"] is True


def test_simulator_rules_and_scoring_buckets():
    assert score_bucket(0) == 0
    assert score_bucket(5) == 0
    assert score_bucket(6) == 1
    assert score_bucket(10) == 1
    assert score_bucket(11) == 2

    sim = BallSimulator(seed=7)
    for _ in range(15):
        ball, _, _ = sim.apply(sim.roll())
        assert ball["innings"] >= 1
        assert 1 <= ball["over_number"] <= 20
        assert 0 <= ball["ball_in_over"] <= 6


def test_ai_grounding_and_numeric_verifier():
    balls = [
        _make_ball(1, over=1, ball=1, batter="Rohit", bowler="Deepak", bat_runs=6),
        _make_ball(2, over=1, ball=2, batter="Rohit", bowler="Deepak", bat_runs=4),
        _make_ball(3, over=1, ball=3, batter="Ishan", bowler="Deepak", bat_runs=1, wicket=True),
    ]
    fact_sheet = compute_scoreboard(balls, innings=1)
    assert verify_grounded_numbers("Rohit has 10 runs off 2 balls.", fact_sheet) is True
    assert verify_grounded_numbers("Rohit hit 99 runs in 12 balls.", fact_sheet) is False

    comm = deterministic_commentary(balls[0])
    assert "SIX" in comm and "Rohit" in comm and "Deepak" in comm


@pytest.mark.asyncio
async def test_ask_refuses_unanswerable_and_rejects_hallucination(monkeypatch):
    balls = [
        _make_ball(1, over=1, ball=1, batter="Rohit", bowler="Deepak", bat_runs=4),
        _make_ball(2, over=1, ball=2, batter="Rohit", bowler="Deepak", bat_runs=6),
    ]
    fact_sheet = compute_scoreboard(balls, innings=1)

    ans_weather = await answer_match_question("What is the weather at the stadium?", fact_sheet)
    assert "can't answer" in ans_weather.lower()

    ans_top = await answer_match_question("Who is the top scorer?", fact_sheet)
    assert "Rohit" in ans_top and "10" in ans_top

    # Simulate an LLM inventing a fake stat when deterministic matcher doesn't handle a question
    async def fake_llm(*_args, **_kwargs):
        return "The team has hit 42 boundaries and 888 runs."

    monkeypatch.setattr("app.ai._has_llm", lambda: True)
    monkeypatch.setattr("app.ai._call_llm", fake_llm)
    ans_guarded = await answer_match_question("Tell me about team momentum", fact_sheet)
    assert "888" not in ans_guarded
    assert "can't answer" in ans_guarded.lower()

    summary = await generate_innings_summary(fact_sheet)
    assert len(summary) == 3


@pytest.mark.asyncio
async def test_hub_fanout_50_subscribers():
    test_hub = MatchHub()
    queues = [test_hub.subscribe("demo") for _ in range(50)]
    await test_hub.publish("demo", {"type": "ball", "seq": 101, "total": 4})
    for q in queues:
        msg = q.get_nowait()
        assert msg["seq"] == 101
        test_hub.unsubscribe("demo", q)


def test_password_policy_and_login_brute_force():
    with TestClient(app) as client:
        weak = client.post(
            "/api/auth/signup",
            json={"email": "weak@x.io", "password": "password", "name": "Weak"},
        )
        assert weak.status_code == 422

        for _ in range(5):
            res = client.post(
                "/api/auth/login",
                json={"email": "brute@x.io", "password": "WrongPassword123"},
            )
            assert res.status_code == 401
        limited = client.post(
            "/api/auth/login",
            json={"email": "brute@x.io", "password": "WrongPassword123"},
        )
        assert limited.status_code == 429


def test_full_contract_auth_predictions_replay_and_chat():
    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}

        # Signup always enforces fan role even if role is sent
        s_res = client.post(
            "/api/auth/signup",
            json={"email": "fan_contract@x.io", "password": "Password123!", "name": "FanOne", "role": "admin"},
        )
        assert s_res.status_code == 201
        fan = s_res.json()
        assert fan["user"]["role"] == "fan"
        fan_h = {"Authorization": f"Bearer {fan['token']}"}

        # Duplicate signup -> 409
        assert (
            client.post("/api/auth/signup", json={"email": "fan_contract@x.io", "password": "Password123!", "name": "Dup"}).status_code
            == 409
        )

        # Admin login & RBAC
        assert client.post("/api/matches/demo/simulate", json={"action": "step"}, headers=fan_h).status_code == 403
        admin = client.post("/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}).json()
        assert "token" in admin
        admin_h = {"Authorization": f"Bearer {admin['token']}"}

        # Stop background loop so steps are completely deterministic in this test
        client.post("/api/matches/demo/simulate", json={"action": "stop"}, headers=admin_h)
        board_before = client.get("/api/matches/demo/scoreboard").json()
        inn = board_before["innings"] or 1
        target_over = min(20, (board_before["currentOver"] or 1) + 2)
        head_seq = client.get("/api/matches").json()[0]["seq"]

        # Prediction before target_over starts -> 201, duplicate -> 409, invalid bucket -> 422
        assert (
            client.post("/api/matches/demo/predictions", json={"innings": inn, "over": target_over, "bucket": "0-5"}, headers=fan_h).status_code
            == 201
        )
        assert (
            client.post("/api/matches/demo/predictions", json={"innings": inn, "over": target_over, "bucket": "6-10"}, headers=fan_h).status_code
            == 409
        )
        assert (
            client.post("/api/matches/demo/predictions", json={"innings": inn, "over": target_over + 1 if target_over < 20 else 20, "bucket": "99+"}, headers=fan_h).status_code
            == 422
        )

        # Step 4 balls deterministically via admin endpoint
        for _ in range(4):
            step_res = client.post("/api/matches/demo/simulate", json={"action": "step"}, headers=admin_h)
            assert step_res.status_code == 200

        # Already-started over 1 must lock (409)
        assert (
            client.post("/api/matches/demo/predictions", json={"innings": inn, "over": 1, "bucket": "6-10"}, headers=fan_h).status_code
            == 409
        )

        # Reconnect replay from head_seq -> must receive head_seq+1 .. head_seq+4 in order with zero gaps
        def next_ball(sock):
            while True:
                msg = sock.receive_json()
                if msg.get("type") == "ball":
                    return msg

        with client.websocket_connect(f"/ws?matchId=demo&since={head_seq}") as ws:
            replayed = [next_ball(ws)["seq"] for _ in range(4)]
            assert replayed == [head_seq + 1, head_seq + 2, head_seq + 3, head_seq + 4]
            # Trigger one live ball while connected
            client.post("/api/matches/demo/simulate", json={"action": "step"}, headers=admin_h)
            live_msg = next_ball(ws)
            assert live_msg["seq"] == head_seq + 5
            assert "scoreboard" in live_msg

        # Chat moderation & rate limit (blocked message still counts against burst quota)
        assert client.post("/api/matches/demo/chat", json={"text": "you are an idiot"}, headers=fan_h).status_code == 422
        fan2 = client.post(
            "/api/auth/signup",
            json={"email": "fan2_contract@x.io", "password": "Password123!", "name": "FanTwo"},
        ).json()
        fan2_h = {"Authorization": f"Bearer {fan2['token']}"}
        statuses = [client.post("/api/matches/demo/chat", json={"text": f"Go team {i}!"}, headers=fan2_h).status_code for i in range(6)]
        assert statuses == [201, 201, 201, 201, 201, 429]

        # Ask grounded stats + refusal
        ask_score = client.post("/api/matches/demo/ask", json={"question": "What is the current score?"}).json()["answer"]
        assert "/" in ask_score
        ask_toss = client.post("/api/matches/demo/ask", json={"question": "Who won the toss?"}).json()["answer"]
        assert "can't answer" in ask_toss.lower()

        # Edge case: since=-1 on REST & WS returns valid ordered balls without 422
        assert client.get("/api/matches/demo/balls?since=-1").json()["balls"][0]["seq"] == 1
        with client.websocket_connect("/ws?matchId=demo&since=-1") as ws_neg:
            assert next_ball(ws_neg)["seq"] == 1

        # Edge case: since ahead of DB does NOT skip future live balls
        cur_seq = client.get("/api/matches").json()[0]["seq"]
        with client.websocket_connect(f"/ws?matchId=demo&since={cur_seq + 500}") as ws_ahead:
            client.post("/api/matches/demo/simulate", json={"action": "step"}, headers=admin_h)
            live_after_ahead = next_ball(ws_ahead)
            assert live_after_ahead["seq"] == cur_seq + 1

        # Edge case: cross-innings prediction isolation (innings+1 over 1 allowed even if innings over 1 locked)
        assert (
            client.post("/api/matches/demo/predictions", json={"innings": inn + 1, "over": 1, "bucket": "6-10"}, headers=fan_h).status_code
            == 201
        )

        # Edge case: leetspeak / punctuation / repeated-char profanity bypass blocked (422)
        for bypass in ("y0u 1d!0t", "f.u.c.k this", "stuuuupid bowler"):
            assert client.post("/api/matches/demo/chat", json={"text": bypass}, headers=fan_h).status_code == 422


def test_zero_overs_rates_and_sixth_ball_extras():
    import math

    # 0.0 overs with wide must not produce NaN or Infinity (innings 1 has no target; innings 2 has finite RRR)
    board1 = compute_scoreboard([_make_ball(1, inn=1, over=1, ball=0, kind="wd", bat_runs=0, extras=1)], innings=1)
    assert board1["overs"] == "0.0"
    assert board1["runRate"] == 0.0
    assert board1["requiredRate"] is None

    board2 = compute_scoreboard([_make_ball(1, inn=2, over=1, ball=0, kind="wd", bat_runs=0, extras=1)], innings=2, prev_innings_runs=150)
    assert board2["overs"] == "0.0"
    assert board2["runRate"] == 0.0
    assert math.isfinite(board2["requiredRate"])

    # Extras on 6th ball (0.5 -> wide) keeps over open at 1 and over_done == False
    sim_local = BallSimulator(seed=1)
    for _ in range(5):
        _, over_done, _ = sim_local.apply("1")
        assert over_done is False
    wide_ball, over_done_wd, _ = sim_local.apply("wd")
    assert wide_ball["over_number"] == 1
    assert wide_ball["ball_in_over"] == 5
    assert over_done_wd is False
    sixth_legal, over_done_6, _ = sim_local.apply("0")
    assert sixth_legal["ball_in_over"] == 6
    assert over_done_6 is True


@pytest.mark.asyncio
async def test_slow_client_backpressure_and_llm_timeout_failover(monkeypatch):
    from app.ai import generate_commentary, moderate_chat

    # Slow client queue overflow removes queue and pushes None sentinel to force clean WS close
    test_hub = MatchHub()
    q = test_hub.subscribe("demo")
    for i in range(2048):
        q.put_nowait({"type": "ball", "seq": i})
    await test_hub.publish("demo", {"type": "ball", "seq": 2049})
    assert q not in test_hub.subs["demo"]
    while not q.empty():
        item = q.get_nowait()
    assert item is None

    # Simulated Gemini 503/timeout spike falls back cleanly to deterministic logic
    async def failing_llm(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.ai._has_llm", lambda: True)
    monkeypatch.setattr("app.ai._call_llm", failing_llm)

    b = _make_ball(1, bat_runs=6)
    comm = await generate_commentary(b, {"runs": 6, "wickets": 0})
    assert "SIX" in comm
    ok, _ = await moderate_chat("Great six by Rohit Sharma!")
    assert ok is False

