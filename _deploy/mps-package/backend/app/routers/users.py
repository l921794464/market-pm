from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select

from ..audit import record
from ..db import get_session
from ..models import now_iso, users
from ..schemas import UserCreateIn, UserUpdateIn
from ..security import hash_password, require_admin

router = APIRouter(prefix="/api/users", tags=["users"])


def _public(u):
    return {
        "id": u["id"], "username": u["username"], "display_name": u["display_name"],
        "role": u["role"], "is_active": bool(u["is_active"]),
        "must_change_password": bool(u["must_change_password"]),
        "last_login_at": u["last_login_at"], "created_at": u["created_at"],
    }


@router.get("")
def list_users(db=Depends(get_session), user=Depends(require_admin)):
    rows = db.execute(select(users).order_by(users.c.id)).mappings()
    return {"items": [_public(r) for r in rows]}


@router.post("")
def create_user(body: UserCreateIn, request: Request, db=Depends(get_session), user=Depends(require_admin)):
    if body.role not in ("admin", "user"):
        raise HTTPException(400, "角色不合法")
    if len(body.password) < 8:
        raise HTTPException(400, "密码至少 8 位")
    exists = db.execute(select(users.c.id).where(users.c.username == body.username)).first()
    if exists:
        raise HTTPException(409, "用户名已存在")
    db.execute(users.insert().values(
        username=body.username, display_name=body.display_name,
        password_hash=hash_password(body.password), role=body.role,
        is_active=True, must_change_password=True, created_at=now_iso(),
    ))
    record(db, user, "USER_CREATE", "user", body.username, {"role": body.role}, request=request)
    db.commit()
    return {"ok": True}


@router.patch("/{uid}")
def update_user(uid: int, body: UserUpdateIn, request: Request, db=Depends(get_session), user=Depends(require_admin)):
    row = db.execute(select(users).where(users.c.id == uid)).mappings().first()
    if not row:
        raise HTTPException(404, "用户不存在")
    values = {}
    if body.display_name is not None:
        values["display_name"] = body.display_name
    if body.role is not None:
        if body.role not in ("admin", "user"):
            raise HTTPException(400, "角色不合法")
        if row["role"] == "admin" and body.role != "admin":
            admins = db.execute(select(users).where((users.c.role == "admin") & (users.c.is_active == True))).all()
            if len(admins) <= 1:
                raise HTTPException(400, "至少保留一个管理员")
        values["role"] = body.role
    if body.is_active is not None:
        if uid == user["id"] and not body.is_active:
            raise HTTPException(400, "不能停用自己")
        if row["role"] == "admin" and not body.is_active:
            admins = db.execute(select(users).where((users.c.role == "admin") & (users.c.is_active == True))).all()
            if len(admins) <= 1:
                raise HTTPException(400, "至少保留一个管理员")
        values["is_active"] = body.is_active
    if body.password:
        if len(body.password) < 8:
            raise HTTPException(400, "密码至少 8 位")
        values["password_hash"] = hash_password(body.password)
        values["must_change_password"] = True
    if values:
        db.execute(users.update().where(users.c.id == uid).values(**values))
    record(db, user, "USER_UPDATE", "user", row["username"], {"fields": list(values.keys())}, request=request)
    db.commit()
    return {"ok": True}
