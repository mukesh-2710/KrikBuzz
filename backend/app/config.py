"""Runtime configuration loaded from environment variables."""
import os
import secrets


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./krikbuzz.db")
    # Render/Neon sometimes provide postgres:// or postgresql:// URLs; normalize for SQLAlchemy async
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+asyncpg" not in url and "+psycopg" not in url:
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    return url


JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-secret")
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_HOURS = int(os.getenv("JWT_EXPIRE_HOURS", "12"))

ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip().lower()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")

CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
REDIS_URL = os.getenv("REDIS_URL", "").strip()

SIM_AUTOSTART = os.getenv("SIM_AUTOSTART", "1") == "1"
SIM_INTERVAL = float(os.getenv("SIM_INTERVAL", "3"))
SIM_SEED = int(os.getenv("SIM_SEED")) if os.getenv("SIM_SEED") else None

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "").strip()

INSTANCE_ID = os.getenv("INSTANCE_ID", secrets.token_hex(6))
