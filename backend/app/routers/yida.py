"""钉钉宜搭数据比对接口（只读）。"""
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select

from .. import yida as yida_mod
from ..audit import record
from ..db import get_session
from ..models import business_tables, get_settings, set_setting
from ..schemas import YidaCompareIn, YidaConfigIn
from ..security import require_admin, require_user

router = APIRouter(prefix="/api/yida", tags=["yida"])

FIELD_KEYS = {
    "app_key": "yida_app_key",
    "app_secret": "yida_app_secret",
    "app_type": "yida_app_type",
    "system_token": "yida_system_token",
    "user_id": "yida_user_id",
    "corp_id": "yida_corp_id",
}


def _mask(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return value[:4] + "*" * (len(value) - 6) + value[-2:]


def _local_counts(db) -> Dict[str, int]:
    tables = business_tables()
    out: Dict[str, int] = {}
    for key, table in tables.items():
        if key not in ("projects", "fb", "multi"):
            continue
        try:
            out[key] = int(db.execute(select(func.count()).select_from(table)).scalar() or 0)
        except Exception:
            out[key] = 0
    return out


@router.get("/overview")
def overview(db=Depends(get_session), user=Depends(require_user)):
    settings = get_settings(db)
    creds = yida_mod.credentials(settings)
    configured = yida_mod.is_configured(creds)
    return {
        "configured": configured,
        "is_admin": user.get("role") == "admin",
        "sets": yida_mod.set_catalog(),
        "local_counts": _local_counts(db),
        "yida": {
            "app_type": creds.get("app_type") or "",
            "user_id": creds.get("user_id") or "",
            "corp_id": creds.get("corp_id") or "",
            "schema_forms": len(yida_mod.load_schemas()),
        },
    }


@router.get("/config")
def read_config(db=Depends(get_session), user=Depends(require_admin)):
    creds = yida_mod.credentials(get_settings(db))
    return {
        "configured": yida_mod.is_configured(creds),
        "app_key": creds.get("app_key") or "",
        "app_secret": _mask(creds.get("app_secret") or ""),
        "app_type": creds.get("app_type") or "",
        "system_token": _mask(creds.get("system_token") or ""),
        "user_id": creds.get("user_id") or "",
        "corp_id": creds.get("corp_id") or "",
    }


@router.put("/config")
def save_config(body: YidaConfigIn, request: Request, db=Depends(get_session),
                user=Depends(require_admin)):
    payload: Dict[str, Any] = body.model_dump()
    changed = []
    for field, setting_key in FIELD_KEYS.items():
        value = payload.get(field)
        if value is None:
            continue
        value = str(value).strip()
        # 脱敏回显值（含 *）不回写，避免把掩码当真实密钥保存
        if field in ("app_secret", "system_token") and (value == "" or "*" in value):
            continue
        set_setting(db, setting_key, value, user["id"])
        changed.append(field)
    db.commit()
    record(db, user, "yida_config_update", "settings", "yida",
           {"fields": changed}, request=request)
    return {"ok": True, "changed": changed}


@router.post("/test")
def test_connection(request: Request, user=Depends(require_user)):
    try:
        result = yida_mod.test_connection()
    except yida_mod.YidaError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@router.post("/compare")
def compare(body: YidaCompareIn, request: Request, db=Depends(get_session),
            user=Depends(require_user)):
    try:
        report = yida_mod.run_compare(body.set_key)
    except yida_mod.YidaError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    summary = report.get("summary") or {}
    record(db, user, "yida_compare", "yida", body.set_key,
           {"matched": summary.get("matched_keys"), "diff": summary.get("diff_cells")},
           request=request)
    return report
