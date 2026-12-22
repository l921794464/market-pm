import csv
import io
import json
import os
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import load_workbook
from sqlalchemy import select

from .audit import record
from .config import IMPORT_DIR
from .db import get_session
from .derived import compute_row, to_date_iso, to_number, to_text, is_blank
from .meta import get_meta, get_sheet
from .models import business_tables, cell_comments, import_jobs, now_iso


def _normalize(col: Dict[str, Any], value: Any) -> Any:
    t = col["type"]
    if t == "date":
        return to_date_iso(value)
    if t == "number":
        return to_number(value)
    if t == "year":
        n = to_number(value)
        return int(n) if n is not None else None
    return to_text(value)


def _map_columns(ws, sheet: Dict[str, Any]) -> Tuple[List[Tuple[Dict[str, Any], int]], List[str], List[str]]:
    actual = {}
    for i in range(1, ws.max_column + 1):
        h = ws.cell(row=1, column=i).value
        actual[i] = ("" if h is None else str(h)).strip()
    mapping: List[Tuple[Dict[str, Any], int]] = []
    used_actual = set()
    used_meta = set()
    for col in sheet["columns"]:
        for i, h in actual.items():
            if i in used_actual:
                continue
            if h == col["header"]:
                mapping.append((col, i))
                used_actual.add(i)
                used_meta.add(col["field"])
                break
    unknown = [h for i, h in actual.items() if i not in used_actual and h]
    missing = [c["header"] for c in sheet["columns"] if c["field"] not in used_meta]
    return mapping, unknown, missing


def _clean_comment(text: str, author: str) -> str:
    if not text:
        return ""
    prefix = f"{author}:\n"
    if author and text.startswith(prefix):
        return text[len(prefix):]
    return text


def parse_file(path: str) -> Dict[str, Any]:
    meta = get_meta()
    wb = load_workbook(path, data_only=False)
    wbv = load_workbook(path, data_only=True)
    result: Dict[str, Any] = {"sheets": {}, "errors": [], "warnings": []}
    for sheet in meta["sheets"]:
        if not sheet["table"]:
            continue
        if sheet["excel_name"] not in wb.sheetnames:
            result["sheets"][sheet["key"]] = {"present": False, "rows": [], "comments": []}
            continue
        ws = wb[sheet["excel_name"]]
        wsv = wbv[sheet["excel_name"]]
        mapping, unknown, missing = _map_columns(ws, sheet)
        key_col = next((c for c, _ in mapping if c["field"] == sheet["key_field"]), None)
        name_col = next((c for c, _ in mapping if c["field"] == sheet["name_field"]), None)
        if not key_col or not name_col:
            result["errors"].append({"sheet": sheet["key"], "row": 1, "message": "缺少主键或名称列，无法导入"})
            result["sheets"][sheet["key"]] = {"present": True, "rows": [], "comments": [], "unknown": unknown, "missing": missing}
            continue
        rows = []
        comments = []
        seen = set()
        for r in range(2, ws.max_row + 1):
            values: Dict[str, Any] = {}
            overrides: Dict[str, Any] = {}
            raw_key = ws.cell(row=r, column=next(i for c, i in mapping if c["field"] == key_col["field"])).value
            raw_name = ws.cell(row=r, column=next(i for c, i in mapping if c["field"] == name_col["field"])).value
            if is_blank(raw_key) and is_blank(raw_name):
                continue
            for col, ci in mapping:
                cell = ws.cell(row=r, column=ci)
                v = cell.value
                if isinstance(v, str) and v.startswith("="):
                    v = wsv.cell(row=r, column=ci).value
                parsed = _normalize(col, v)
                if col["editable"]:
                    if parsed is not None:
                        values[col["field"]] = parsed
                    if not is_blank(v) and parsed is None and col["type"] in ("number", "year"):
                        result["errors"].append({
                            "sheet": sheet["key"], "row": r, "column": col["letter"],
                            "header": col["header"], "message": f"无法解析：{str(v)[:60]}",
                        })
                    elif not is_blank(v) and parsed is None and col["type"] == "date":
                        result["warnings"].append({
                            "sheet": sheet["key"], "row": r, "column": col["letter"],
                            "header": col["header"], "message": f"日期无法识别，已留空：{str(v)[:60]}",
                        })
                else:
                    raw = ws.cell(row=r, column=ci).value
                    if not is_blank(raw) and not (isinstance(raw, str) and raw.startswith("=")) and parsed is not None:
                        overrides[col["field"]] = parsed
            key_val = to_text(values.get(sheet["key_field"]))
            name_val = to_text(values.get(sheet["name_field"]))
            if not key_val:
                result["errors"].append({"sheet": sheet["key"], "row": r, "message": "主键为空"})
            if not name_val:
                result["errors"].append({"sheet": sheet["key"], "row": r, "message": "名称为空"})
            if sheet["key"] in ("projects", "fb") and key_val:
                if key_val in seen:
                    result["errors"].append({"sheet": sheet["key"], "row": r, "message": f"文件内主键重复：{key_val}"})
                seen.add(key_val)
            derived = compute_row(sheet, values)
            values.update(derived)
            values.update(overrides)
            values["source_row"] = r
            rows.append(values)
            for col, ci in mapping:
                cell = ws.cell(row=r, column=ci)
                if cell.comment is not None:
                    author = cell.comment.author or ""
                    comments.append({
                        "record_key": key_val or "",
                        "column_letter": col["letter"],
                        "author": author,
                        "text": _clean_comment(cell.comment.text, author),
                    })
        result["sheets"][sheet["key"]] = {
            "present": True, "rows": rows, "comments": comments,
            "unknown": unknown, "missing": missing,
        }
    return result


def _existing_keys(db, sheet: Dict[str, Any]) -> set:
    if sheet["key"] == "multi":
        return set()
    table = business_tables()[sheet["key"]]
    key_col = table.c[sheet["key_field"]]
    return {r[0] for r in db.execute(select(key_col).where(key_col.isnot(None))).all()}


def analyze(db, path: str, filename: str, user_id: int) -> Dict[str, Any]:
    parsed = parse_file(path)
    meta = get_meta()
    summary = {"file": filename, "sheets": {}, "errors": parsed["errors"][:500], "error_count": len(parsed["errors"]),
               "warnings": parsed["warnings"][:200], "warning_count": len(parsed["warnings"])}
    for sheet in meta["sheets"]:
        if not sheet["table"]:
            continue
        info = parsed["sheets"].get(sheet["key"], {"present": False, "rows": [], "comments": []})
        if not info["present"]:
            summary["sheets"][sheet["key"]] = {"present": False}
            continue
        keys = _existing_keys(db, sheet)
        rows = info["rows"]
        new = update = 0
        for row in rows:
            k = row.get(sheet["key_field"])
            if sheet["key"] == "multi":
                new += 1
            elif k in keys:
                update += 1
            else:
                new += 1
        summary["sheets"][sheet["key"]] = {
            "present": True,
            "title": sheet["title"],
            "total": len(rows),
            "new": new,
            "update": update,
            "comments": len(info["comments"]),
            "unknown": info.get("unknown", [])[:20],
            "missing": info.get("missing", [])[:20],
        }
    job_id = uuid.uuid4().hex
    stored = IMPORT_DIR / f"{job_id}.xlsx"
    with open(path, "rb") as src, open(stored, "wb") as dst:
        dst.write(src.read())
    db.execute(import_jobs.insert().values(
        id=job_id, filename=filename, stored_path=str(stored), user_id=user_id,
        status="analyzed", summary_json=json.dumps(summary, ensure_ascii=False, default=str),
        created_at=now_iso(),
        expires_at=(datetime.now().replace(hour=23, minute=59, second=59)).isoformat(timespec="seconds"),
    ))
    db.commit()
    summary["job_id"] = job_id
    return summary


def execute(db, job_id: str, mode: str, conflict: str, user: dict) -> Dict[str, Any]:
    job = db.execute(select(import_jobs).where(import_jobs.c.id == job_id)).mappings().first()
    if not job:
        raise ValueError("导入任务不存在或已过期")
    path = job["stored_path"]
    if not os.path.exists(path):
        raise ValueError("上传文件已清理，请重新上传")
    parsed = parse_file(path)
    tables = business_tables()
    meta = get_meta()
    result = {"job_id": job_id, "mode": mode, "conflict": conflict, "sheets": {}}
    from .backups import create_backup
    backup = create_backup(db, kind="pre_import", user_id=user["id"], note=job["filename"])
    result["backup"] = backup.get("filename")
    for sheet in meta["sheets"]:
        if not sheet["table"]:
            continue
        info = parsed["sheets"].get(sheet["key"], {"present": False, "rows": [], "comments": []})
        if not info["present"]:
            continue
        table = tables[sheet["key"]]
        rows = info["rows"]
        key_field = sheet["key_field"]
        inserted = updated = skipped = deleted = 0
        if mode == "replace" or sheet["key"] == "multi":
            deleted = db.execute(table.delete()).rowcount or 0
            db.execute(cell_comments.delete().where(cell_comments.c.sheet_key == sheet["key"]))
            for row in rows:
                payload = {c["field"]: row.get(c["field"]) for c in sheet["columns"]}
                payload.update({
                    "source_row": row.get("source_row"), "version": 1,
                    "created_at": now_iso(), "updated_at": now_iso(),
                    "created_by": user["id"], "updated_by": user["id"],
                })
                if sheet.get("folder"):
                    payload["folder_path"] = None
                db.execute(table.insert().values(**payload))
                inserted += 1
        else:
            existing = {}
            key_col = table.c[key_field]
            for r in db.execute(select(table.c.id, key_col)).mappings():
                existing[r[key_field]] = r["id"]
            touched_keys = []
            seen = set()
            for row in rows:
                key = row.get(key_field)
                if key in seen:
                    skipped += 1
                    continue
                seen.add(key)
                touched_keys.append(key)
                payload = {c["field"]: row.get(c["field"]) for c in sheet["columns"]}
                payload.update({"source_row": row.get("source_row"), "updated_at": now_iso(), "updated_by": user["id"]})
                if key in existing:
                    if conflict == "skip":
                        skipped += 1
                        continue
                    payload["version"] = table.c.version + 1
                    db.execute(table.update().where(table.c.id == existing[key]).values(**payload))
                    updated += 1
                else:
                    payload.update({"version": 1, "created_at": now_iso(), "created_by": user["id"]})
                    if sheet.get("folder"):
                        payload["folder_path"] = None
                    db.execute(table.insert().values(**payload))
                    inserted += 1
            if touched_keys:
                for i in range(0, len(touched_keys), 500):
                    chunk = touched_keys[i:i + 500]
                    db.execute(cell_comments.delete().where(
                        (cell_comments.c.sheet_key == sheet["key"]) & (cell_comments.c.record_key.in_(chunk))))
        for c in info["comments"]:
            if not c["record_key"]:
                continue
            db.execute(cell_comments.insert().values(
                sheet_key=sheet["key"], record_key=c["record_key"], column_letter=c["column_letter"],
                author=c["author"], text=c["text"], created_at=now_iso(),
            ))
        result["sheets"][sheet["key"]] = {
            "inserted": inserted, "updated": updated, "skipped": skipped, "deleted": deleted,
        }
        record(db, user, "IMPORT", sheet["key"], sheet["title"], {
            "file": job["filename"], "mode": mode, "conflict": conflict,
            "inserted": inserted, "updated": updated, "skipped": skipped, "deleted": deleted,
            "comments": len(info["comments"]),
        })
    db.execute(import_jobs.update().where(import_jobs.c.id == job_id).values(status="done"))
    db.commit()
    return result


def write_errors_csv(errors: List[Dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["工作表", "行号", "列", "表头", "错误信息"])
    for e in errors:
        writer.writerow([e.get("sheet", ""), e.get("row", ""), e.get("column", ""), e.get("header", ""), e.get("message", "")])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
