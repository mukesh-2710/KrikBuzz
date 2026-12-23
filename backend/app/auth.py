"""Password hashing, JWT creation, and server-side role enforcement."""
from datetime import timedelta
import hashlib
import hmac
import secrets
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import JWT_ALGORITHM, JWT_EXPIRE_HOURS, JWT_SECRET
from app.db import User, get_db, now_utc

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()
    return f"{salt.hex()}:{digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, _ = stored_hash.split(":", 1)
        expected = hash_password(password, bytes.fromhex(salt_hex))
        return hmac.compare_digest(expected, stored_hash)
    except ValueError:
        return False


def create_token_payload(user: User) -> dict:
    exp = now_utc() + timedelta(hours=JWT_EXPIRE_HOURS)
    token = jwt.encode(
        {"sub": str(user.id), "role": user.role, "exp": exp},
        JWT_SECRET,
        algorithm=JWT_ALGORITHM,
    )
    return {
        "token": token,
        "user": {
            "id": user.id,
            "email": user.email,
            "name": user.name,
            "role": user.role,
        },
    }


async def get_current_user(
    cred: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not cred:
        raise HTTPException(status_code=401, detail="Missing bearer token")
    try:
        payload = jwt.decode(cred.credentials, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=401, detail="Unknown user")
    if user.is_banned:
        raise HTTPException(status_code=403, detail="Account is banned")
    return user


async def require_moderator_or_admin(user: User = Depends(get_current_user)) -> User:
    if user.role not in ("admin", "moderator"):
        raise HTTPException(status_code=403, detail="Moderator or admin only")
    return user


async def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    return user
