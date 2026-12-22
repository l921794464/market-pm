"""诊断 ledger 表数据格式和 dashboard 接口计算"""
import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from sqlalchemy import func, select
from app.db import init_engine
import app.db as dbmod
from app.models import business_tables

init_engine()
db = dbmod.SessionLocal()
ledger = business_tables().get("project_ledger")
projects = business_tables()["projects"]

print("=== 1. ledger 表前 10 行 ===")
rows = db.execute(select(ledger).limit(10)).mappings().all()
for r in rows:
    d = dict(r)
    print(f"  id={d.get('id')} type={d.get('type')} amount={d.get('amount')} occurred_at={repr(d.get('occurred_at'))} year={d.get('year')}")

print("\n=== 2. ledger 按年份统计 ===")
rows = db.execute(
    select(ledger.c.type, ledger.c.year, func.sum(ledger.c.amount)).group_by(ledger.c.type, ledger.c.year)
).all()
for r in rows:
    print(f"  type={r[0]} year={r[1]} sum={r[2]}")

print("\n=== 3. 模拟 dashboard 查询（2026年） ===")
# 开票：occurred_at >= 2026-01-01 AND <= 2026-12-31
inv = db.execute(
    select(func.coalesce(func.sum(ledger.c.amount), 0.0))
    .where(ledger.c.type == "invoice")
    .where(ledger.c.occurred_at >= "2026-01-01")
    .where(ledger.c.occurred_at <= "2026-12-31")
).scalar()
print(f"  开票 2026: {inv}")

pay = db.execute(
    select(func.coalesce(func.sum(ledger.c.amount), 0.0))
    .where(ledger.c.type == "payment")
    .where(ledger.c.occurred_at >= "2026-01-01")
    .where(ledger.c.occurred_at <= "2026-12-31")
).scalar()
print(f"  回款 2026: {pay}")

# 按 year 字段查
inv2 = db.execute(
    select(func.coalesce(func.sum(ledger.c.amount), 0.0))
    .where(ledger.c.type == "invoice")
    .where(ledger.c.year == 2026)
).scalar()
print(f"  开票 2026(by year field): {inv2}")

pay2 = db.execute(
    select(func.coalesce(func.sum(ledger.c.amount), 0.0))
    .where(ledger.c.type == "payment")
    .where(ledger.c.year == 2026)
).scalar()
print(f"  回款 2026(by year field): {pay2}")

print("\n=== 4. 合同额（按 c_g 签订日期年份=2026） ===")
contract = db.execute(
    select(func.coalesce(func.sum(projects.c.c_k), 0.0))
    .where(func.strftime("%Y", projects.c.c_g) == "2026")
    .where(projects.c.c_k.isnot(None))
).scalar()
print(f"  合同额 2026(by c_g year): {contract}")

# 按 c_l 承接年份
contract2 = db.execute(
    select(func.coalesce(func.sum(projects.c.c_k), 0.0))
    .where(projects.c.c_l == 2026)
    .where(projects.c.c_k.isnot(None))
).scalar()
print(f"  合同额 2026(by c_l year): {contract2}")

db.close()
