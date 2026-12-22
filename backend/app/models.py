from datetime import datetime
from typing import Any, Dict

from sqlalchemy import (
    Boolean, Column, Float, Index, Integer, String, Table, Text, text,
)

from . import db as dbmod
from .db import metadata
from .meta import get_meta

TYPE_MAP = {
    "number": Float,
    "year": Integer,
    "date": String(24),
    "text": Text,
}


def _business_table(sheet: Dict[str, Any]) -> Table:
    name = sheet["table"]
    existing = metadata.tables.get(name)
    if existing is not None:
        return existing
    cols = [Column("id", Integer, primary_key=True, autoincrement=True)]
    for c in sheet["columns"]:
        cols.append(Column(c["field"], TYPE_MAP.get(c["type"], Text)))
    if sheet.get("pairs"):
        # 动态明细：超出模板固定列数的记录以 JSON 存放，无需改表结构
        cols.append(Column("ledger_extra", Text))
    cols.extend([
        Column("source_row", Integer),
        Column("version", Integer, nullable=False, server_default="1"),
        Column("created_at", String(30)),
        Column("updated_at", String(30)),
        Column("created_by", Integer),
        Column("updated_by", Integer),
    ])
    return Table(name, metadata, *cols)


users = Table(
    "users", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("username", String(64), nullable=False, unique=True),
    Column("display_name", String(64), nullable=False),
    Column("password_hash", Text, nullable=False),
    Column("role", String(16), nullable=False, server_default="user"),
    Column("is_active", Boolean, nullable=False, server_default="1"),
    Column("must_change_password", Boolean, nullable=False, server_default="0"),
    Column("failed_attempts", Integer, nullable=False, server_default="0"),
    Column("locked_until", String(30)),
    Column("last_login_at", String(30)),
    Column("created_at", String(30)),
)

sessions = Table(
    "sessions", metadata,
    Column("token_hash", String(128), primary_key=True),
    Column("user_id", Integer, nullable=False),
    Column("created_at", String(30)),
    Column("expires_at", String(30)),
    Column("last_seen_at", String(30)),
    Column("ip", String(64)),
    Column("user_agent", Text),
)

audit_logs = Table(
    "audit_logs", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer),
    Column("username", String(64)),
    Column("action", String(32), nullable=False),
    Column("resource_type", String(32)),
    Column("resource_key", Text),
    Column("result", String(16), nullable=False, server_default="success"),
    Column("detail", Text),
    Column("ip", String(64)),
    Column("user_agent", Text),
    Column("created_at", String(30), nullable=False),
)
Index("ix_audit_created", audit_logs.c.created_at)
Index("ix_audit_user", audit_logs.c.user_id)
Index("ix_audit_action", audit_logs.c.action)
Index("ix_audit_resource", audit_logs.c.resource_type)

# AI 助手查询日志（记录系统如何理解问题、执行得怎么样）
ai_query_logs = Table(
    "ai_query_logs", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", Integer),
    Column("question", Text, nullable=False),
    Column("plan_json", Text),       # 模型生成的查询计划
    Column("sheet", String(32)),       # 实际查询的表
    Column("source", String(32)),     # llm / rule / llm_chat / sql_direct / report_template
    Column("ok", Integer, nullable=False, server_default="1"),
    Column("degraded", Integer, nullable=False, server_default="0"),
    Column("error", Text),
    Column("rows", Integer),           # 返回行数
    Column("took_ms", Integer),
    Column("model", String(64)),
    Column("created_at", String(30), nullable=False),
)
Index("ix_ai_query_created", ai_query_logs.c.created_at)
Index("ix_ai_query_user", ai_query_logs.c.user_id)
Index("ix_ai_query_source", ai_query_logs.c.source)

cell_comments = Table(
    "cell_comments", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("sheet_key", String(16), nullable=False),
    Column("record_key", Text, nullable=False),
    Column("column_letter", String(4), nullable=False),
    Column("author", String(64)),
    Column("text", Text),
    Column("created_at", String(30)),
)
Index("ux_comment", cell_comments.c.sheet_key, cell_comments.c.record_key, cell_comments.c.column_letter, unique=True)

settings = Table(
    "settings", metadata,
    Column("key", String(64), primary_key=True),
    Column("value", Text),
    Column("updated_at", String(30)),
    Column("updated_by", Integer),
)

backups = Table(
    "backups", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("filename", Text, nullable=False),
    Column("path", Text, nullable=False),
    Column("size_bytes", Integer),
    Column("kind", String(16)),
    Column("status", String(16), nullable=False, server_default="success"),
    Column("note", Text),
    Column("created_at", String(30)),
)

import_jobs = Table(
    "import_jobs", metadata,
    Column("id", String(64), primary_key=True),
    Column("filename", Text),
    Column("stored_path", Text),
    Column("user_id", Integer),
    Column("status", String(16), nullable=False, server_default="analyzed"),
    Column("summary_json", Text),
    Column("created_at", String(30)),
    Column("expires_at", String(30)),
)

# 开票回款明细表（替代原 projects 宽表 11 对明细列）
project_ledger = Table(
    "project_ledger", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("project_id", Integer, nullable=False, index=True),
    Column("sheet_key", String(16), nullable=False, server_default="projects", index=True),
    Column("type", String(16), nullable=False, index=True),  # invoice | payment
    Column("amount", Float),
    Column("occurred_at", String(24)),
    Column("year", Integer, index=True),
    Column("note", Text),
    Column("created_at", String(30)),
    Column("updated_at", String(30)),
)


def business_tables() -> Dict[str, Table]:
    meta = get_meta()
    out = {}
    for sheet in meta["sheets"]:
        if sheet["table"]:
            out[sheet["key"]] = _business_table(sheet)
    return out


def create_schema():
    business_tables()
    metadata.create_all(dbmod.engine)
    _migrate_business_columns()
    _create_indexes()
    _create_triggers()


def _migrate_business_columns():
    """为已部署的库补齐新增列：动态明细 ledger_extra / 移除旧的独立资料路径列。"""
    meta = get_meta()
    with dbmod.engine.begin() as conn:
        for sheet in meta["sheets"]:
            table = sheet.get("table")
            if not table:
                continue
            info = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            if not info:
                continue
            existing = {r[1] for r in info}
            if sheet.get("pairs") and "ledger_extra" not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN ledger_extra TEXT"))
            if "folder_path" in existing:
                try:
                    conn.execute(text(f"ALTER TABLE {table} DROP COLUMN folder_path"))
                except Exception:
                    pass


def _create_indexes():
    meta = get_meta()
    tbl_map = {s["key"]: s["table"] for s in meta["sheets"] if s["table"]}
    with dbmod.engine.begin() as conn:
        def idx(name, table, col, unique=False, where=None):
            if table not in metadata.tables:
                return
            t = metadata.tables[table]
            if col not in t.c:
                return
            ddl = f"CREATE {'UNIQUE ' if unique else ''}INDEX IF NOT EXISTS {name} ON {table} ({col})"
            if where:
                ddl += f" WHERE {where}"
            conn.execute(text(ddl))

        idx("ux_projects_code", "projects", "c_a", unique=True, where="c_a <> ''")
        idx("ux_fb_code", "fb_services", "c_a", unique=True, where="c_a <> ''")
        for col in ("c_l", "c_f", "c_bz", "c_bw", "c_bx", "c_by", "c_k", "c_n", "c_o", "c_p", "c_r"):
            idx(f"ix_projects_{col}", tbl_map.get("projects"), col)
        for col in ("c_q", "c_r", "c_ba", "c_f"):
            idx(f"ix_fb_{col}", tbl_map.get("fb"), col)
        for col in ("c_a", "c_f"):
            idx(f"ix_multi_{col}", tbl_map.get("multi"), col)
        idx("ix_comments_key", "cell_comments", "sheet_key")


def _create_triggers():
    with dbmod.engine.begin() as conn:
        conn.execute(text(
            "CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_logs "
            "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"
        ))
        conn.execute(text(
            "CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_logs "
            "BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END"
        ))


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def get_settings(db) -> Dict[str, str]:
    from .config import DEFAULT_SETTINGS
    result = dict(DEFAULT_SETTINGS)
    for row in db.execute(settings.select()).mappings():
        result[row["key"]] = row["value"]
    return result


def set_setting(db, key: str, value: str, user_id=None):
    exists = db.execute(settings.select().where(settings.c.key == key)).first()
    if exists:
        db.execute(settings.update().where(settings.c.key == key).values(
            value=value, updated_at=now_iso(), updated_by=user_id))
    else:
        db.execute(settings.insert().values(key=key, value=value, updated_at=now_iso(), updated_by=user_id))
