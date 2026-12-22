import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import Float, and_, cast, func, or_, select

from ..audit import diff_values, record
from ..db import get_session
from ..derived import compute_row, to_number
from ..meta import field_map, get_meta, get_sheet
from ..models import audit_logs, business_tables, cell_comments, get_settings, now_iso
from ..schemas import QueryIn
from ..security import require_admin, require_user

router = APIRouter(prefix="/api", tags=["records"])


def _ledger_payload(raw: Any) -> str:
    """规范化动态明细，仅保存有内容的记录。"""
    if isinstance(raw, str):
        return raw
    rows = []
    if isinstance(raw, list):
        for r in raw:
            if not isinstance(r, dict):
                continue
            clean = {}
            for k, v in r.items():
                if v is None or (isinstance(v, str) and not v.strip()):
                    continue
                clean[k] = v.strip() if isinstance(v, str) else v
            if clean:
                rows.append(clean)
    return json.dumps(rows, ensure_ascii=False)


def _sheet_or_404(key: str):
    try:
        sheet = get_sheet(key)
    except KeyError:
        raise HTTPException(404, "工作表不存在")
    if not sheet["table"]:
        raise HTTPException(400, "该工作表为只读汇总表")
    return sheet


def _validate_fields(sheet, fields):
    valid = {c["field"] for c in sheet["columns"]}
    return [f for f in fields if f in valid]


def _convert(sheet, key, value):
    fm = field_map(sheet)
    col = fm.get(key)
    if not col:
        return value
    if col["type"] in ("number", "year"):
        n = to_number(value)
        if n is None:
            return None
        return int(n) if col["type"] == "year" else n
    if value is None:
        return None
    return str(value)


def apply_filters(stmt, table, sheet, filters):
    fm = field_map(sheet)
    for f in filters:
        key, op, value = f.key, f.op, f.value
        if key not in fm:
            continue
        col = table.c.get(key)
        if col is None:
            continue
        if op in ("eq", "ne"):
            v = _convert(sheet, key, value)
            stmt = stmt.where(col == v if op == "eq" else col != v)
        elif op == "contains":
            stmt = stmt.where(col.like(f"%{value}%"))
        elif op == "in":
            if isinstance(value, list):
                stmt = stmt.where(col.in_([_convert(sheet, key, v) for v in value]))
        elif op == "gte":
            stmt = stmt.where(col >= _convert(sheet, key, value))
        elif op == "lte":
            stmt = stmt.where(col <= _convert(sheet, key, value))
        elif op == "between" and isinstance(value, list) and len(value) == 2:
            lo = _convert(sheet, key, value[0])
            hi = _convert(sheet, key, value[1])
            if lo is not None and hi is not None:
                stmt = stmt.where(and_(col >= lo, col <= hi))
        elif op == "empty":
            stmt = stmt.where(or_(col.is_(None), col == ""))
        elif op == "not_empty":
            stmt = stmt.where(and_(col.isnot(None), col != ""))
    return stmt


def _keyword_clause(table, sheet, keyword):
    # 支持空格分隔的多关键词：每个关键词在多字段上 OR 命中，关键词之间也 OR（叠加搜索）
    fields = [sheet["key_field"], sheet["name_field"], "c_e", "c_d", "c_c"]
    tokens = [t.strip() for t in str(keyword or "").split() if t.strip()]
    if not tokens:
        return None
    clauses = []
    for f in fields:
        if f and f in table.c:
            for tok in tokens:
                clauses.append(table.c[f].like(f"%{tok}%"))
    return or_(*clauses) if clauses else None


@router.get("/meta")
def get_metadata(user=Depends(require_user)):
    meta = get_meta()
    sheets = []
    for s in meta["sheets"]:
        sheets.append({
            "key": s["key"], "title": s["title"], "excel_name": s["excel_name"],
            "editable": s["editable"], "key_field": s["key_field"], "key_header": s["key_header"],
            "name_field": s["name_field"], "folder": s["folder"], "columns": s["columns"],
            "folder_field": s.get("folder_field"), "ledger": s.get("ledger"),
            "pairs": s["pairs"], "default_visible": s["default_visible"],
            "metrics": s["metrics"], "dimensions": s["dimensions"], "charts": s["charts"],
        })
    return {"sheets": sheets, "role": user["role"]}


@router.post("/sheets/{sheet_key}/query")
def query_records(sheet_key: str, body: QueryIn, db=Depends(get_session), user=Depends(require_user)):
    sheet = _sheet_or_404(sheet_key)
    table = business_tables()[sheet_key]
    fields = _validate_fields(sheet, body.fields or sheet["default_visible"])
    if "id" not in fields:
        fields.append("id")
    if "version" not in fields:
        fields.append("version")
    select_cols = [table.c[f] for f in fields if f in table.c]
    stmt = select(*select_cols)
    count_stmt = select(func.count()).select_from(table)
    stmt = apply_filters(stmt, table, sheet, body.filters)
    count_stmt = apply_filters(count_stmt, table, sheet, body.filters)
    if body.keyword:
        clause = _keyword_clause(table, sheet, body.keyword)
        if clause is not None:
            stmt = stmt.where(clause)
            count_stmt = count_stmt.where(clause)
    total = db.execute(count_stmt).scalar() or 0
    # 默认按编号降序，让最新编号的条目排在最前
    default_sort = sheet["key_field"] if sheet.get("key_field") in table.c else "id"
    use_default_sort = not (body.sort and body.sort in table.c)
    sort = default_sort if use_default_sort else body.sort
    order_col = table.c[sort]
    # sort 未显式指定时，强制降序；显式指定则尊重 body.order
    force_desc = use_default_sort
    stmt = stmt.order_by(order_col.asc() if (body.order == "asc" and not force_desc) else order_col.desc())
    page = max(1, body.page)
    # 上限提升到 5000：承接项目总表取消分页后需一次性拉取全部数据
    page_size = min(max(1, body.page_size), 5000)
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    items = [dict(r) for r in db.execute(stmt).mappings()]

    agg_exprs = []
    for m in sheet.get("metrics", []):
        if m["field"] in table.c:
            agg_exprs.append(func.sum(cast(table.c[m["field"]], Float)).label(m["field"]))
    agg_stmt = select(*agg_exprs) if agg_exprs else None
    aggregates = {}
    if agg_stmt is not None:
        agg_stmt = apply_filters(agg_stmt, table, sheet, body.filters)
        if body.keyword:
            clause = _keyword_clause(table, sheet, body.keyword)
            if clause is not None:
                agg_stmt = agg_stmt.where(clause)
        row = db.execute(agg_stmt).mappings().first()
        aggregates = {k: float(v or 0) for k, v in dict(row).items()} if row else {}
    return {"items": items, "total": total, "page": page, "page_size": page_size, "aggregates": aggregates}


def _get_row(db, sheet, table, rid):
    row = db.execute(select(table).where(table.c.id == rid)).mappings().first()
    if not row:
        raise HTTPException(404, "记录不存在")
    return dict(row)


@router.get("/sheets/{sheet_key}/distinct")
def distinct_values(sheet_key: str, column: str, keyword: str = "", db=Depends(get_session), user=Depends(require_user)):
    sheet = _sheet_or_404(sheet_key)
    table = business_tables()[sheet_key]
    if column not in table.c:
        raise HTTPException(400, "列不存在")
    stmt = select(table.c[column]).where(table.c[column].isnot(None)).where(table.c[column] != "")
    if keyword:
        stmt = stmt.where(table.c[column].like(f"%{keyword}%"))
    stmt = stmt.distinct().limit(500)
    return {"values": [r[0] for r in db.execute(stmt).all()]}


@router.get("/sheets/{sheet_key}/exists")
def value_exists(sheet_key: str, field: str, value: str, exclude_id: int = 0, db=Depends(get_session), user=Depends(require_user)):
    _sheet_or_404(sheet_key)
    table = business_tables()[sheet_key]
    if field not in table.c:
        raise HTTPException(400, "列不存在")
    val = (value or "").strip()
    if not val:
        return {"exists": False, "id": None}
    stmt = select(table.c.id).where(table.c[field] == val)
    if exclude_id:
        stmt = stmt.where(table.c.id != exclude_id)
    row = db.execute(stmt).first()
    return {"exists": bool(row), "id": row[0] if row else None}


@router.get("/sheets/{sheet_key}/{rid}")
def get_record(sheet_key: str, rid: int, db=Depends(get_session), user=Depends(require_user)):
    sheet = _sheet_or_404(sheet_key)
    table = business_tables()[sheet_key]
    row = _get_row(db, sheet, table, rid)
    key = row.get(sheet["key_field"])
    comments = [dict(c) for c in db.execute(
        select(cell_comments).where(
            (cell_comments.c.sheet_key == sheet_key) & (cell_comments.c.record_key == str(key))
        )).mappings()]
    logs = [dict(x) for x in db.execute(
        select(audit_logs).where(
            (audit_logs.c.resource_type == sheet_key) & (audit_logs.c.resource_key == str(key))
        ).order_by(audit_logs.c.id.desc()).limit(20)).mappings()]
    return {"record": row, "comments": comments, "logs": logs}


@router.post("/sheets/{sheet_key}")
def create_record(sheet_key: str, payload: Dict[str, Any], request: Request, db=Depends(get_session), user=Depends(require_user)):
    sheet = _sheet_or_404(sheet_key)
    table = business_tables()[sheet_key]
    values = {}
    fm = field_map(sheet)
    for k, v in payload.items():
        if k in fm and fm[k]["editable"]:
            values[k] = _convert(sheet, k, v)
    if "ledger_extra" in payload:
        values["ledger_extra"] = _ledger_payload(payload["ledger_extra"])
    values["c_a"] = (values.get("c_a") or "").strip()
    if not values.get("c_a"):
        raise HTTPException(400, f"{sheet['key_header']}不能为空")
    if not values.get(sheet["name_field"]):
        raise HTTPException(400, "名称不能为空")
    exists = db.execute(select(table.c.id).where(table.c[sheet["key_field"]] == values["c_a"])).first()
    if exists:
        raise HTTPException(409, f"{sheet['key_header']}已存在")
    values.update(compute_row(sheet, values, get_settings(db)))
    values.update({
        "version": 1, "created_at": now_iso(), "updated_at": now_iso(),
        "created_by": user["id"], "updated_by": user["id"],
    })
    result = db.execute(table.insert().values(**values))
    rid = result.inserted_primary_key[0]
    record(db, user, "CREATE", sheet_key, str(values["c_a"]), {
        "title": sheet["title"], "key": values["c_a"],
    }, request=request)
    db.commit()
    return {"id": rid}


@router.patch("/sheets/{sheet_key}/{rid}")
def update_record(sheet_key: str, rid: int, payload: Dict[str, Any], request: Request, db=Depends(get_session), user=Depends(require_user)):
    sheet = _sheet_or_404(sheet_key)
    table = business_tables()[sheet_key]
    old = _get_row(db, sheet, table, rid)
    if "version" in payload and int(payload["version"]) != int(old.get("version") or 1):
        raise HTTPException(409, "数据已被其他用户修改，请刷新后重试")
    fm = field_map(sheet)
    values = {}
    for k, v in payload.items():
        if k in fm and fm[k]["editable"]:
            values[k] = _convert(sheet, k, v)
    if "ledger_extra" in payload:
        values["ledger_extra"] = _ledger_payload(payload["ledger_extra"])
    merged = dict(old)
    merged.update(values)
    settings = get_settings(db)
    derived = compute_row(sheet, merged, settings)
    merged.update(derived)
    values.update({k: merged[k] for k in derived if k in table.c})
    if "c_a" in values:
        new_key = (values.get("c_a") or "").strip()
        if not new_key:
            raise HTTPException(400, f"{sheet['key_header']}不能为空")
        if new_key != old.get("c_a"):
            exists = db.execute(select(table.c.id).where(table.c["c_a"] == new_key)).first()
            if exists:
                raise HTTPException(409, f"{sheet['key_header']}已存在")
            db.execute(cell_comments.update().where(
                (cell_comments.c.sheet_key == sheet_key) & (cell_comments.c.record_key == str(old.get("c_a")))
            ).values(record_key=new_key))
    values.update({"version": int(old.get("version") or 1) + 1, "updated_at": now_iso(), "updated_by": user["id"]})
    db.execute(table.update().where(table.c.id == rid).values(**values))
    labels = {c["field"]: c["header"] for c in sheet["columns"]}
    changes = diff_values(old, {**old, **values}, labels)
    record(db, user, "UPDATE", sheet_key, str(values.get("c_a", old.get("c_a"))), {
        "title": sheet["title"], "changes": changes,
    }, request=request)
    db.commit()
    return {"id": rid, "version": values["version"]}


@router.delete("/sheets/{sheet_key}/{rid}")
def delete_record(sheet_key: str, rid: int, request: Request, db=Depends(get_session), user=Depends(require_admin)):
    sheet = _sheet_or_404(sheet_key)
    table = business_tables()[sheet_key]
    old = _get_row(db, sheet, table, rid)
    key = str(old.get(sheet["key_field"]) or rid)
    db.execute(table.delete().where(table.c.id == rid))
    db.execute(cell_comments.delete().where(
        (cell_comments.c.sheet_key == sheet_key) & (cell_comments.c.record_key == key)))
    record(db, user, "DELETE", sheet_key, key, {
        "title": sheet["title"], "snapshot": {k: v for k, v in old.items() if not k.startswith("c_") or v is not None},
    }, request=request)
    db.commit()
    return {"deleted": rid}


@router.post("/sheets/{sheet_key}/bulk-delete")
def bulk_delete(sheet_key: str, payload: Dict[str, Any], request: Request, db=Depends(get_session), user=Depends(require_admin)):
    sheet = _sheet_or_404(sheet_key)
    table = business_tables()[sheet_key]
    ids = payload.get("ids") or []
    deleted = 0
    for rid in ids:
        row = db.execute(select(table).where(table.c.id == rid)).mappings().first()
        if not row:
            continue
        row = dict(row)
        key = str(row.get(sheet["key_field"]) or rid)
        db.execute(table.delete().where(table.c.id == rid))
        db.execute(cell_comments.delete().where(
            (cell_comments.c.sheet_key == sheet_key) & (cell_comments.c.record_key == key)))
        record(db, user, "DELETE", sheet_key, key, {"title": sheet["title"], "snapshot": row}, request=request)
        deleted += 1
    db.commit()
    return {"deleted": deleted}


@router.post("/sheets/{sheet_key}/recalculate")
def recalculate(sheet_key: str, request: Request, db=Depends(get_session), user=Depends(require_admin)):
    sheet = _sheet_or_404(sheet_key)
    table = business_tables()[sheet_key]
    rows = [dict(r) for r in db.execute(select(table)).mappings()]
    settings = get_settings(db)
    changed = 0
    for row in rows:
        derived = compute_row(sheet, row, settings)
        db.execute(table.update().where(table.c.id == row["id"]).values(**derived))
        changed += 1
    record(db, user, "RECALCULATE", sheet_key, sheet["title"], {"rows": changed}, request=request)
    db.commit()
    return {"rows": changed}
