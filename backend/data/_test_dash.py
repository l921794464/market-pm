"""直接测试 dashboard summary 的查询逻辑，定位 500 根因"""
import sys, io, traceback
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

from sqlalchemy import and_, func, select
from app.db import init_engine
import app.db as dbmod

init_engine()
db = dbmod.SessionLocal()

try:
    projects = dbmod.business_tables["projects"] if hasattr(dbmod, 'business_tables') else None
    from app.models import business_tables
    projects = business_tables["projects"]
    fb = business_tables["fb"]
    ledger = business_tables.get("project_ledger")
    
    print(f"projects table: {projects}")
    print(f"fb table: {fb}")
    print(f"ledger table: {ledger}")
    
    # 测试 1: 合同额
    print("\n=== 测试1: 合同额（按签订年份） ===")
    contract_where = [func.strftime("%Y", projects.c.c_g) == "2026"]
    q_k = db.scalar(
        select(func.coalesce(func.sum(projects.c.c_k), 0.0))
        .where(and_(*contract_where, projects.c.c_k.isnot(None)))
    )
    print(f"  c_k sum: {q_k}")
    
    # 测试 2: 产值
    print("\n=== 测试2: 产值（按承接年份 c_l=2026） ===")
    proj_where = [projects.c.c_l == 2026]
    q_market = db.scalar(select(func.coalesce(func.sum(projects.c.c_u), 0.0)).where(and_(*proj_where)))
    print(f"  market: {q_market}")
    
    # 测试 3: ledger
    print("\n=== 测试3: ledger 明细 ===")
    if ledger:
        rows = db.execute(
            select(ledger.c.occurred_at, ledger.c.amount).where(ledger.c.type == "invoice").limit(5)
        ).all()
        print(f"  invoice rows: {len(rows)}")
    else:
        print("  ledger NOT in business_tables!")
    
    # 测试 4: FB
    print("\n=== 测试4: FB 分包欠款 ===")
    fb_sub = db.scalar(select(func.coalesce(func.sum(fb.c.c_m), 0.0)).where(fb.c.c_q == 2026))
    print(f"  subcontract: {fb_sub}")
    
    print("\n=== 全部测试通过 ===")
    
except Exception as e:
    print(f"\n!!! ERROR !!!")
    traceback.print_exc()
finally:
    db.close()
