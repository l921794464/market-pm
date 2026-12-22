import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Cookie, Depends, HTTPException, Request, Response
from sqlalchemy import select

from .config import SESSION_HOURS
from .db import get_session
from .models import sessions, users

COOKIE_NAME = "mps_session"
_PBKDF2_ROUNDS = 260000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return "pbkdf2_sha256${}${}${}".format(
        _PBKDF2_ROUNDS,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(hash_b64)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(rounds))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(db, user_id: int, ip: str, ua: str) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now()
    db.execute(sessions.insert().values(
        token_hash=_token_hash(token),
        user_id=user_id,
        created_at=now.isoformat(timespec="seconds"),
        expires_at=(now + timedelta(hours=SESSION_HOURS)).isoformat(timespec="seconds"),
        last_seen_at=now.isoformat(timespec="seconds"),
        ip=ip,
        user_agent=ua[:500],
    ))
    db.commit()
    return token


def delete_session(db, token: str):
    db.execute(sessions.delete().where(sessions.c.token_hash == _token_hash(token)))
    db.commit()


def revoke_user_sessions(db, user_id: int):
    db.execute(sessions.delete().where(sessions.c.user_id == user_id))
    db.commit()


def set_cookie(response: Response, token: str):
    response.set_cookie(
        COOKIE_NAME, token, max_age=SESSION_HOURS * 3600,
        httponly=True, samesite="lax", path="/",
    )


def clear_cookie(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")


def current_user(request: Request, db=Depends(get_session)) -> Optional[dict]:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    th = _token_hash(token)
    row = db.execute(select(sessions).where(sessions.c.token_hash == th)).mappings().first()
    if not row:
        return None
    if row["expires_at"] < datetime.now().isoformat(timespec="seconds"):
        db.execute(sessions.delete().where(sessions.c.token_hash == th))
        db.commit()
        return None
    user = db.execute(select(users).where(users.c.id == row["user_id"])).mappings().first()
    if not user or not user["is_active"]:
        return None
    db.execute(sessions.update().where(sessions.c.token_hash == th).values(
        last_seen_at=datetime.now().isoformat(timespec="seconds")))
    db.commit()
    return dict(user)


def require_user(user: Optional[dict] = Depends(current_user)) -> dict:
    if not user:
        raise HTTPException(status_code=401, detail="未登录或会话已过期")
    return user


def require_admin(user: dict = Depends(require_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def user_agent(request: Request) -> str:
    return request.headers.get("user-agent", "")[:500]
