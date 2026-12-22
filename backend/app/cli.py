import argparse
import shutil
import sys
from pathlib import Path

from sqlalchemy import func, select

from .backups import create_backup
from .bootstrap import seed_admin
from .config import IMPORT_DIR, SOURCE_TEMPLATE
from . import db as dbmod
from .db import init_engine
from .excel_import import analyze, execute
from .meta import load_meta
from .models import business_tables, create_schema, users
from .template_builder import build_export_template


def _admin(db):
    row = db.execute(select(users).where(users.c.role == "admin").order_by(users.c.id)).mappings().first()
    if not row:
        seed_admin(db)
        row = db.execute(select(users).where(users.c.role == "admin").order_by(users.c.id)).mappings().first()
    return dict(row)


def cmd_bootstrap(args):
    if args.import_source:
        src = Path(args.import_source)
        if not src.exists():
            raise SystemExit(f"源文件不存在：{src}")
        shutil.copy2(src, SOURCE_TEMPLATE)
        print(f"已复制源模板 -> {SOURCE_TEMPLATE}")
    load_meta(force=True)
    init_engine()
    create_schema()
    db = dbmod.SessionLocal()
    try:
        seed_admin(db)
        admin = _admin(db)
        tables = business_tables()
        count = db.execute(select(func.count()).select_from(tables["projects"])).scalar() or 0
        if count == 0:
            print("开始首次导入，请稍候……")
            summary = analyze(db, str(SOURCE_TEMPLATE), SOURCE_TEMPLATE.name, admin["id"])
            print(f"校验完成：错误 {summary.get('error_count', 0)} 条")
            result = execute(db, summary["job_id"], "replace", "overwrite", admin)
            print(f"导入完成：{result['sheets']}")
        else:
            print(f"数据库已有 {count} 条项目，跳过首次导入")
    finally:
        db.close()
    build_export_template(force=True)
    print("初始化完成")
    print("默认管理员：admin / Admin@123456（首次登录需修改密码）")


def cmd_verify(args):
    init_engine()
    db = dbmod.SessionLocal()
    try:
        from .derived import compute_row
        from .meta import get_meta
        meta = get_meta()
        tables = business_tables()
        total_diff = 0
        for sheet in meta["sheets"]:
            if not sheet["table"]:
                continue
            table = tables[sheet["key"]]
            rows = [dict(r) for r in db.execute(select(table)).mappings()]
            diff = 0
            for row in rows:
                calc = compute_row(sheet, row)
                for k, v in calc.items():
                    old = row.get(k)
                    if isinstance(v, (int, float)) and isinstance(old, (int, float)):
                        if abs(float(v) - float(old)) > 1e-6:
                            diff += 1
                    elif (v or "") != (old or ""):
                        diff += 1
            print(f"{sheet['title']}: {len(rows)} 行，差异 {diff}")
            total_diff += diff
        print("校验完成" if total_diff == 0 else f"存在差异：{total_diff}")
    finally:
        db.close()


def cmd_backup(args):
    init_engine()
    db = dbmod.SessionLocal()
    try:
        print(create_backup(db, kind="manual"))
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("bootstrap")
    p.add_argument("--import-source", default=None)
    p.set_defaults(func=cmd_bootstrap)
    p = sub.add_parser("verify")
    p.set_defaults(func=cmd_verify)
    p = sub.add_parser("backup")
    p.set_defaults(func=cmd_backup)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
