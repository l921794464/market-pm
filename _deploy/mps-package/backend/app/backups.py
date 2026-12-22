import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select

from .audit import record
from .config import BACKUP_DIR, DB_PATH
from .db import get_session, reset_engine
from .models import backups, get_settings, now_iso

_scheduler: Optional[BackgroundScheduler] = None
JOB_ID = "daily-backup"


def _system_user(user_id=None):
    if user_id is None:
        return None
    return {"id": user_id, "username": "system"}


def create_backup(db, kind: str = "manual", user_id: Optional[int] = None, note: str = "") -> Dict[str, Any]:
    settings = get_settings(db)
    directory = Path(settings.get("backup_dir") or BACKUP_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"app_{stamp}_{kind}.db"
    target = directory / filename
    tmp = target.with_suffix(".tmp")
    src = sqlite3.connect(str(DB_PATH))
    try:
        src.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        dst = sqlite3.connect(str(tmp))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    tmp.replace(target)
    size = target.stat().st_size
    db.execute(backups.insert().values(
        filename=filename, path=str(target), size_bytes=size, kind=kind,
        status="success", note=note, created_at=now_iso(),
    ))
    record(db, _system_user(user_id), "BACKUP", "backup", filename, {
        "kind": kind, "size_bytes": size, "note": note,
    })
    db.commit()
    return {"filename": filename, "path": str(target), "size_bytes": size, "kind": kind}


def cleanup(db, user_id: Optional[int] = None) -> Dict[str, Any]:
    settings = get_settings(db)
    days = int(settings.get("retention_days") or 30)
    max_files = int(settings.get("max_backups") or 100)
    cutoff = datetime.now() - timedelta(days=days)
    rows = db.execute(select(backups).order_by(backups.c.created_at.desc())).mappings().all()
    removed = []
    for idx, row in enumerate(rows):
        created = datetime.fromisoformat(row["created_at"]) if row["created_at"] else datetime.now()
        too_old = created < cutoff
        too_many = idx >= max_files
        if too_old or too_many:
            try:
                p = Path(row["path"])
                if p.exists():
                    p.unlink()
            except Exception:
                pass
            db.execute(backups.delete().where(backups.c.id == row["id"]))
            removed.append(row["filename"])
    if removed:
        record(db, _system_user(user_id), "BACKUP_CLEANUP", "backup", "", {
            "removed": removed, "retention_days": days, "max_backups": max_files,
        })
        db.commit()
    return {"removed": removed}


def _parse_time(value: str):
    try:
        h, m = value.split(":")
        return int(h), int(m)
    except Exception:
        return 2, 30


def _daily_job():
    db = next(get_session())
    try:
        create_backup(db, kind="auto")
        cleanup(db)
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
    finally:
        db.close()


def reschedule():
    global _scheduler
    if _scheduler is None:
        _scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
        _scheduler.start()
    try:
        _scheduler.remove_job(JOB_ID)
    except Exception:
        pass
    db = next(get_session())
    try:
        settings = get_settings(db)
    finally:
        db.close()
    if settings.get("backup_enabled") != "1":
        return
    hour, minute = _parse_time(settings.get("backup_time", "02:30"))
    _scheduler.add_job(_daily_job, CronTrigger(hour=hour, minute=minute, timezone="Asia/Shanghai"), id=JOB_ID)


def shutdown():
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
    _scheduler = None


def restore(backup_id: int, user: dict) -> Dict[str, Any]:
    db = next(get_session())
    try:
        row = db.execute(select(backups).where(backups.c.id == backup_id)).mappings().first()
        if not row:
            raise ValueError("备份不存在")
        src_path = Path(row["path"])
        if not src_path.exists():
            raise ValueError("备份文件不存在")
        pre = create_backup(db, kind="pre_restore", user_id=user["id"], note=row["filename"])
        record(db, user, "RESTORE", "backup", row["filename"], {"pre_restore_backup": pre["filename"]})
        db.commit()
    finally:
        db.close()
    from .db import engine
    engine.dispose()
    shutil.copy2(src_path, DB_PATH)
    for suffix in ("-wal", "-shm"):
        p = Path(str(DB_PATH) + suffix)
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass
    reset_engine()
    db2 = next(get_session())
    try:
        record(db2, user, "RESTORE_DONE", "backup", row["filename"], {"restored": True})
        db2.commit()
    finally:
        db2.close()
    return {"restored": row["filename"]}
