"""Runtime configuration loaded from environment variables."""
import os
import secrets
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./krikbuzz.db")
    # Render/Neon sometimes provide postgres:// or postgresql:// URLs; normalize for SQLAlchemy async
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+asyncpg" not in url and "+psycopg" not in url:
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]
    if url.startswith("postgresql+asyncpg://"):
        parsed = urlsplit(url)
        params = parse_qsl(parsed.query, keep_blank_values=True)
        normalized = []
        ssl_value = None
        for key, value in params:
            if key == "sslmode":
                ssl_value = value
            elif key == "ssl":
                ssl_value = value
            elif key != "channel_binding":
                normalized.append((key, value))
        if ssl_value is not None:
            normalized.append(("ssl", ssl_value))
        else:
            normalized.append(("ssl", "require"))
        query = urlencode(normalized)
        url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment))
    return url


JWT_SECRET = os.getenv("JWT_SECRET", "").strip()
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_HOURS = int(os.getenv("JWT_EXPIRE_HOURS", "12"))

ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip().lower()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")

CORS_ORIGINS = [
    o.strip()
    for o in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if o.strip()
]
REDIS_URL = os.getenv("REDIS_URL", "").strip()

SIM_AUTOSTART = os.getenv("SIM_AUTOSTART", "1") == "1"
SIM_INTERVAL = float(os.getenv("SIM_INTERVAL", "3"))
SIM_SEED = int(os.getenv("SIM_SEED")) if os.getenv("SIM_SEED") else None

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "").strip()

INSTANCE_ID = os.getenv("INSTANCE_ID", secrets.token_hex(6))


def validate_startup_config() -> None:
    """Fail fast before binding a server with unsafe or incomplete configuration."""
    if not JWT_SECRET:
        raise RuntimeError("JWT_SECRET is required")
    if len(JWT_SECRET) < 32:
        raise RuntimeError("JWT_SECRET must be at least 32 characters")
    if any(JWT_SECRET.lower().startswith(value) for value in ("changeme", "change-me", "secret", "your-secret-key")):
        raise RuntimeError("JWT_SECRET must not be a known placeholder")
    if not ADMIN_EMAIL or not ADMIN_PASSWORD:
        raise RuntimeError("ADMIN_EMAIL and ADMIN_PASSWORD are required")
    if len(ADMIN_PASSWORD) < 12:
        raise RuntimeError("ADMIN_PASSWORD must be at least 12 characters")
    if not any(c.islower() for c in ADMIN_PASSWORD):
        raise RuntimeError("ADMIN_PASSWORD must contain a lowercase letter")
    if not any(c.isupper() for c in ADMIN_PASSWORD):
        raise RuntimeError("ADMIN_PASSWORD must contain an uppercase letter")
    if not any(c.isdigit() for c in ADMIN_PASSWORD):
        raise RuntimeError("ADMIN_PASSWORD must contain a digit")
    if not any(not c.isalnum() for c in ADMIN_PASSWORD):
        raise RuntimeError("ADMIN_PASSWORD must contain a special character")
    if JWT_EXPIRE_HOURS < 1 or JWT_EXPIRE_HOURS > 24:
        raise RuntimeError("JWT_EXPIRE_HOURS must be between 1 and 24")
    if not CORS_ORIGINS or "*" in CORS_ORIGINS:
        raise RuntimeError("CORS_ORIGINS must contain explicit origins and must not use wildcard")
