from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select

from ..audit import record
from ..db import get_session
from ..models import now_iso, users
from ..schemas import ChangePasswordIn, LoginIn
from ..security import (
    clear_cookie, create_session, current_user, delete_session, hash_password,
    require_user, revoke_user_sessions, set_cookie, verify_password, COOKIE_NAME,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _public(user):
    return {
        "id": user["id"], "username": user["username"], "display_name": user["display_name"],
        "role": user["role"], "must_change_password": bool(user["must_change_password"]),
    }


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db=Depends(get_session)):
    row = db.execute(select(users).where(users.c.username == body.username)).mappings().first()
    if not row:
        record(db, None, "LOGIN_FAILED", "auth", body.username, {"reason": "用户不存在"}, result="failed", request=request)
        db.commit()
        raise HTTPException(401, "账号或密码错误")
    if not row["is_active"]:
        record(db, dict(row), "LOGIN_FAILED", "auth", body.username, {"reason": "账号已停用"}, result="failed", request=request)
        db.commit()
        raise HTTPException(403, "账号已停用")
    locked = row["locked_until"]
    if locked and locked > datetime.now().isoformat(timespec="seconds"):
        record(db, dict(row), "LOGIN_FAILED", "auth", body.username, {"reason": "账号锁定"}, result="failed", request=request)
        db.commit()
        raise HTTPException(423, "账号已锁定，请稍后重试")
    if not verify_password(body.password, row["password_hash"]):
        attempts = int(row["failed_attempts"] or 0) + 1
        values = {"failed_attempts": attempts}
        if attempts >= 5:
            values["locked_until"] = (datetime.now() + timedelta(minutes=15)).isoformat(timespec="seconds")
            values["failed_attempts"] = 0
        db.execute(users.update().where(users.c.id == row["id"]).values(**values))
        record(db, dict(row), "LOGIN_FAILED", "auth", body.username, {"reason": "密码错误", "attempts": attempts}, result="failed", request=request)
        db.commit()
        raise HTTPException(401, "账号或密码错误")
    db.execute(users.update().where(users.c.id == row["id"]).values(
        failed_attempts=0, locked_until=None, last_login_at=now_iso()))
    token = create_session(db, row["id"], request.client.host if request.client else "", request.headers.get("user-agent", ""))
    record(db, dict(row), "LOGIN", "auth", body.username, {"role": row["role"]}, request=request)
    db.commit()
    set_cookie(response, token)
    fresh = db.execute(select(users).where(users.c.id == row["id"])).mappings().first()
    return _public(fresh)


@router.post("/logout")
def logout(request: Request, response: Response, db=Depends(get_session), user=Depends(require_user)):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        delete_session(db, token)
    record(db, user, "LOGOUT", "auth", user["username"], None, request=request)
    db.commit()
    clear_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(user=Depends(require_user)):
    return _public(user)


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, db=Depends(get_session), user=Depends(require_user)):
    row = db.execute(select(users).where(users.c.id == user["id"])).mappings().first()
    if not verify_password(body.old_password, row["password_hash"]):
        record(db, user, "PASSWORD_CHANGE", "user", user["username"], {"reason": "旧密码错误"}, result="failed", request=request)
        db.commit()
        raise HTTPException(400, "旧密码错误")
    pwd = body.new_password
    if len(pwd) < 8 or not any(c.isalpha() for c in pwd) or not any(c.isdigit() for c in pwd):
        raise HTTPException(400, "新密码至少 8 位，且包含字母和数字")
    db.execute(users.update().where(users.c.id == user["id"]).values(
        password_hash=hash_password(pwd), must_change_password=False))
    record(db, user, "PASSWORD_CHANGE", "user", user["username"], {"result": "ok"}, request=request)
    db.commit()
    return {"ok": True}
