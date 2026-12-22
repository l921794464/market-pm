import json
import os
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy import select

from ..audit import record
from ..config import IMPORT_DIR, MAX_IMPORT_MB
from ..db import get_session
from ..excel_export import export_workbook
from ..excel_import import analyze, execute, write_errors_csv
from ..models import get_settings, import_jobs, now_iso
from ..schemas import ImportExecuteIn
from ..security import require_user

router = APIRouter(prefix="/api/excel", tags=["excel"])


@router.post("/import/analyze")
async def import_analyze(request: Request, file: UploadFile = File(...), db=Depends(get_session), user=Depends(require_user)):
    if not file.filename or not file.filename.lower().endswith(".xlsx"):
        raise HTTPException(400, "仅支持 .xlsx 文件")
    content = await file.read()
    if len(content) > MAX_IMPORT_MB * 1024 * 1024:
        raise HTTPException(400, f"文件不能超过 {MAX_IMPORT_MB} MB")
    tmp = IMPORT_DIR / f"upload_{uuid.uuid4().hex}.xlsx"
    tmp.write_bytes(content)
    try:
        summary = analyze(db, str(tmp), file.filename, user["id"])
    finally:
        if tmp.exists():
            tmp.unlink()
    record(db, user, "IMPORT_ANALYZE", "excel", file.filename, {
        "sheets": {k: {kk: vv for kk, vv in v.items() if kk in ("total", "new", "update")} for k, v in summary["sheets"].items()},
        "error_count": summary.get("error_count", 0),
    }, request=request)
    db.commit()
    return summary


@router.post("/import/execute")
def import_execute(body: ImportExecuteIn, request: Request, db=Depends(get_session), user=Depends(require_user)):
    if body.mode not in ("merge", "replace") or body.conflict not in ("overwrite", "skip"):
        raise HTTPException(400, "参数不合法")
    try:
        result = execute(db, body.job_id, body.mode, body.conflict, user)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(400, str(exc))
    except Exception as exc:
        db.rollback()
        record(db, user, "IMPORT", "excel", body.job_id, {"error": str(exc)}, result="failed", request=request)
        db.commit()
        raise HTTPException(500, f"导入失败：{exc}")
    return result


@router.get("/import/{job_id}/errors")
def import_errors(job_id: str, db=Depends(get_session), user=Depends(require_user)):
    row = db.execute(select(import_jobs).where(import_jobs.c.id == job_id)).mappings().first()
    if not row:
        raise HTTPException(404, "导入任务不存在")
    summary = json.loads(row["summary_json"] or "{}")
    data = write_errors_csv(summary.get("errors", []))
    return Response(data, media_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": "attachment; filename=import_errors.csv"
    })


@router.get("/export")
def export_all(request: Request, db=Depends(get_session), user=Depends(require_user)):
    settings = get_settings(db)
    path = export_workbook(db, settings)
    record(db, user, "EXPORT", "excel", path.name, {
        "filename": path.name, "size_bytes": path.stat().st_size,
    }, request=request)
    db.commit()
    return FileResponse(
        path, filename=path.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Cache-Control": "no-store"},
    )
