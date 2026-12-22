import json
from datetime import datetime
from io import BytesIO
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import func, or_, select

from ..audit import record
from ..db import get_session
from ..meta import get_sheet
from ..models import audit_logs, business_tables, users
from ..schemas import AuditQueryIn
from ..security import require_user

router = APIRouter(prefix="/api/audit", tags=["audit"])

ACTION_LABELS = {
    "LOGIN": "登录", "LOGIN_FAILED": "登录失败", "LOGOUT": "退出",
    "CREATE": "新增", "UPDATE": "修改", "DELETE": "删除",
    "IMPORT": "导入", "IMPORT_ANALYZE": "导入校验", "EXPORT": "导出",
    "OPEN_FOLDER": "打开资料", "BACKUP": "备份", "BACKUP_CLEANUP": "清理备份",
    "RESTORE": "恢复", "RESTORE_DONE": "恢复完成", "RECALCULATE": "重算",
    "USER_CREATE": "新增账号", "USER_UPDATE": "修改账号", "PASSWORD_CHANGE": "修改密码",
    "SETTINGS_UPDATE": "修改设置",
}


def _stmt(body: AuditQueryIn):
    stmt = select(audit_logs)
    if body.username:
        stmt = stmt.where(audit_logs.c.username.like(f"%{body.username}%"))
    if body.action:
        stmt = stmt.where(audit_logs.c.action == body.action)
    if body.resource_type:
        stmt = stmt.where(audit_logs.c.resource_type == body.resource_type)
    if body.result:
        stmt = stmt.where(audit_logs.c.result == body.result)
    if body.date_from:
        stmt = stmt.where(audit_logs.c.created_at >= body.date_from)
    if body.date_to:
        stmt = stmt.where(audit_logs.c.created_at <= body.date_to + " 23:59:59")
    if body.keyword:
        kw = f"%{body.keyword}%"
        stmt = stmt.where(or_(
            audit_logs.c.resource_key.like(kw),
            audit_logs.c.detail.like(kw),
            audit_logs.c.username.like(kw),
        ))
    return stmt


@router.post("/query")
def query(body: AuditQueryIn, db=Depends(get_session), user=Depends(require_user)):
    stmt = _stmt(body)
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar() or 0
    page = max(1, body.page)
    size = min(max(1, body.page_size), 200)
    rows = db.execute(stmt.order_by(audit_logs.c.id.desc()).offset((page - 1) * size).limit(size)).mappings()
    items = []
    for r in rows:
        d = dict(r)
        d["action_label"] = ACTION_LABELS.get(d["action"], d["action"])
        items.append(d)
    return {"items": items, "total": total, "page": page, "page_size": size}


@router.get("/record/{sheet_key}/{rid}")
def record_logs(sheet_key: str, rid: int, db=Depends(get_session), user=Depends(require_user)):
    try:
        sheet = get_sheet(sheet_key)
    except KeyError:
        raise HTTPException(404, "工作表不存在")
    table = business_tables().get(sheet_key)
    if not table:
        return {"items": []}
    row = db.execute(select(table.c[sheet["key_field"]]).where(table.c.id == rid)).first()
    if not row:
        return {"items": []}
    key = str(row[0])
    logs = db.execute(select(audit_logs).where(
        (audit_logs.c.resource_type == sheet_key) & (audit_logs.c.resource_key == key)
    ).order_by(audit_logs.c.id.desc()).limit(50)).mappings()
    return {"items": [dict(x) for x in logs]}


@router.get("/export")
def export_logs(
    request: Request,
    username: Optional[str] = None, action: Optional[str] = None, resource_type: Optional[str] = None,
    result: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None,
    keyword: Optional[str] = None,
    db=Depends(get_session), user=Depends(require_user),
):
    body = AuditQueryIn(username=username, action=action, resource_type=resource_type, result=result,
                        date_from=date_from, date_to=date_to, keyword=keyword, page=1, page_size=50000)
    rows = db.execute(_stmt(body).order_by(audit_logs.c.id.desc()).limit(50000)).mappings()
    wb = Workbook()
    ws = wb.active
    ws.title = "操作日志"
    headers = ["时间", "操作人", "角色", "操作类型", "资源类型", "资源标识", "结果", "IP", "详情"]
    ws.append(headers)
    for c in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=c)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1668DC")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    role_map = {u["id"]: u["role"] for u in db.execute(select(users)).mappings()}
    for r in rows:
        ws.append([
            r["created_at"], r["username"], role_map.get(r["user_id"], ""),
            ACTION_LABELS.get(r["action"], r["action"]), r["resource_type"], r["resource_key"],
            "成功" if r["result"] == "success" else "失败", r["ip"], r["detail"],
        ])
    widths = [20, 14, 10, 14, 12, 28, 8, 16, 100]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:I{ws.max_row}"
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    record(db, user, "EXPORT", "audit", "操作日志", {"filters": body.model_dump(exclude_none=True)}, request=request)
    db.commit()
    filename = f"操作日志_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})
