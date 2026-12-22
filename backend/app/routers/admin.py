import json
import os
from pathlib import Path
from typing import Any, Dict
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select

from ..audit import record
from ..backups import cleanup, create_backup, reschedule, restore
from ..config import DEFAULT_SETTINGS
from ..db import get_session
from ..folder import (
    assistant_zip, fix_unc_root, is_allowed, open_in_explorer, project_folder, protocol_url,
    resolve_folder, server_addresses, shortcut_bytes,
)
from ..meta import get_sheet
from ..models import backups, business_tables, get_settings, now_iso, set_setting, users
from ..schemas import RestoreIn, SettingsIn
from ..security import require_admin, require_user, verify_password

router = APIRouter(prefix="/api", tags=["admin"])


@router.get("/settings")
def read_settings(db=Depends(get_session), user=Depends(require_admin)):
    return get_settings(db)


def _sync_folder_paths(db, old_root: str, new_root: str):
    """当项目资料 UNC 根目录变更时，批量同步所有 projects 表的 c_i 路径。

    对每条已有 c_i 的记录，调用 fix_unc_root 替换旧 UNC 前缀为新 UNC 前缀。
    """
    old_root = (old_root or "").rstrip("\\/")
    new_root = (new_root or "").rstrip("\\/")
    if not new_root or old_root == new_root:
        return 0
    table = business_tables().get("projects")
    if table is None or "c_i" not in table.c:
        return 0
    rows = db.execute(select(table)).mappings()
    synced = 0
    for row in rows:
        old_path = row["c_i"]
        if not old_path:
            continue
        new_path = fix_unc_root(old_path, new_root)
        if new_path != old_path:
            db.execute(table.update().where(table.c.id == row["id"]).values(c_i=new_path))
            synced += 1
    return synced


@router.patch("/settings")
def update_settings(body: SettingsIn, request: Request, db=Depends(get_session), user=Depends(require_admin)):
    old = get_settings(db)
    changed = {}
    for k, v in body.values.items():
        if k not in DEFAULT_SETTINGS:
            continue
        if old.get(k) != str(v):
            changed[k] = {"old": old.get(k), "new": str(v)}
            set_setting(db, k, str(v), user["id"])
    # 项目资料 UNC 根目录变更时，批量同步所有已存的 c_i 路径
    synced = 0
    if "unc_root" in changed:
        synced = _sync_folder_paths(db, changed["unc_root"]["old"], changed["unc_root"]["new"])
    extra_detail = {"changes": changed}
    if synced:
        extra_detail["folder_paths_synced"] = synced
    record(db, user, "SETTINGS_UPDATE", "settings", "", extra_detail, request=request)
    db.commit()
    if "backup_enabled" in changed or "backup_time" in changed:
        reschedule()
    return get_settings(db)


@router.get("/backups")
def list_backups(db=Depends(get_session), user=Depends(require_admin)):
    rows = db.execute(select(backups).order_by(backups.c.id.desc())).mappings()
    return {"items": [dict(r) for r in rows]}


@router.post("/backups/run")
def run_backup(request: Request, db=Depends(get_session), user=Depends(require_admin)):
    result = create_backup(db, kind="manual", user_id=user["id"])
    return result


@router.delete("/backups/{bid}")
def delete_backup(bid: int, request: Request, db=Depends(get_session), user=Depends(require_admin)):
    row = db.execute(select(backups).where(backups.c.id == bid)).mappings().first()
    if not row:
        raise HTTPException(404, "备份不存在")
    try:
        p = Path(row["path"])
        if p.exists():
            p.unlink()
    except Exception:
        pass
    db.execute(backups.delete().where(backups.c.id == bid))
    record(db, user, "BACKUP_CLEANUP", "backup", row["filename"], {"manual_delete": True}, request=request)
    db.commit()
    return {"ok": True}


@router.post("/backups/{bid}/restore")
def restore_backup(bid: int, body: RestoreIn, request: Request, db=Depends(get_session), user=Depends(require_admin)):
    row = db.execute(select(users).where(users.c.id == user["id"])).mappings().first()
    if not verify_password(body.password, row["password_hash"]):
        raise HTTPException(400, "密码错误")
    try:
        return restore(bid, user)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


def _folder_target(db, sheet_key: str, rid: int):
    try:
        sheet = get_sheet(sheet_key)
    except KeyError:
        raise HTTPException(404, "工作表不存在")
    if not sheet.get("folder"):
        raise HTTPException(400, "该工作表未配置项目资料目录")
    table = business_tables()[sheet_key]
    row = db.execute(select(table).where(table.c.id == rid)).mappings().first()
    if not row:
        raise HTTPException(404, "记录不存在")
    settings = get_settings(db)
    path = project_folder(dict(row), settings)
    return path, settings


@router.get("/folder/path/{sheet_key}/{rid}")
def folder_path(sheet_key: str, rid: int, request: Request, db=Depends(get_session), user=Depends(require_user)):
    path, settings = _folder_target(db, sheet_key, rid)
    client = (request.client.host if request.client else "").lower()
    return {
        "path": path,
        "exists": os.path.exists(path),
        "allowed": is_allowed(path, settings),
        "is_local": client in server_addresses(),
        "protocol_url": protocol_url(path),
        "shortcut_url": f"/api/folder/shortcut/{sheet_key}/{rid}",
    }


@router.post("/folder/open/{sheet_key}/{rid}")
def open_folder(sheet_key: str, rid: int, request: Request, db=Depends(get_session), user=Depends(require_user)):
    path, settings = _folder_target(db, sheet_key, rid)
    if not is_allowed(path, settings):
        raise HTTPException(403, "路径不在允许目录范围内")
    if not os.path.exists(path):
        raise HTTPException(404, f"文件夹不存在：{path}")
    try:
        open_in_explorer(path)
    except Exception as exc:
        raise HTTPException(500, f"打开失败：{exc}")
    record(db, user, "OPEN_FOLDER", sheet_key, str(rid), {"path": path}, request=request)
    db.commit()
    return {"opened": True, "path": path, "client": request.client.host if request.client else ""}


@router.get("/folder/shortcut/{sheet_key}/{rid}")
def folder_shortcut(sheet_key: str, rid: int, db=Depends(get_session), user=Depends(require_user)):
    path, settings = _folder_target(db, sheet_key, rid)
    table = business_tables()[sheet_key]
    sheet = get_sheet(sheet_key)
    code = db.execute(select(table.c[sheet["key_field"]]).where(table.c.id == rid)).scalar()
    name = f"{code} 项目资料.url"
    return Response(shortcut_bytes(path), media_type="application/internet-shortcut", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"
    })


@router.get("/folder/assistant")
def download_assistant(db=Depends(get_session), user=Depends(require_user)):
    settings = get_settings(db)
    data = assistant_zip(settings)
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + quote("项目资料打开助手.zip"),
        "Cache-Control": "no-store",
    })
