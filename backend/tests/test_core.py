import os, time
os.environ.update(
    DATABASE_URL="sqlite+aiosqlite:///./test.db",
    JWT_SECRET="test-only-jwt-secret-that-is-at-least-32-characters",
    SIM_INTERVAL="0.03",
    SIM_SEED="7",
    ADMIN_EMAIL="a@x.io",
    ADMIN_PASSWORD="AdminPass123!",
)
if os.path.exists("test.db"): os.remove("test.db")
from fastapi.testclient import TestClient
from app.main import app
def test_all():
    with TestClient(app) as c:
        assert c.get("/api/health").json() == {"status": "ok"}
        f = c.post("/api/auth/signup", json={"email": "f@x.io", "password": "Password123!", "name": "Fan"}).json()
        H = {"Authorization": "Bearer " + f["token"]}
        assert c.post("/api/matches/demo/simulate", headers=H).status_code == 403
        a = c.post("/api/auth/login", json={"email": "a@x.io", "password": "AdminPass123!"}).json()
        assert c.post("/api/matches/demo/simulate", headers={"Authorization": "Bearer " + a["token"]}).status_code == 200
        time.sleep(1.5)
        b = c.get("/api/matches/demo/balls?since=0").json()["balls"]; seqs = [x["seq"] for x in b]
        assert len(b) > 10 and seqs == sorted(set(seqs)) and seqs[0] == 1
        with c.websocket_connect("/ws?matchId=demo&since=3") as w:
            got = [w.receive_json()["seq"] for _ in range(8)]
        assert got[0] == 4 and got == list(range(4, 12))  # replay in order, no gaps/dupes, then live
        assert c.post("/api/matches/demo/chat", json={"text": "you idiot"}, headers=H).status_code == 422
        codes = [c.post("/api/matches/demo/chat", json={"text": "nice"}, headers=H).status_code for _ in range(6)]
        assert codes[-1] == 429
        assert c.post("/api/matches/demo/predictions", json={"innings": 1, "over": 1, "bucket": "6-10"}, headers=H).status_code == 409  # over 1 already started
        assert c.post("/api/matches/demo/predictions", json={"innings": 1, "over": 20, "bucket": "6-10"}, headers=H).status_code in (201, 409)
        assert "answer" in c.post("/api/matches/demo/ask", json={"question": "Who is the top scorer?"}).json()
