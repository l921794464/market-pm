"""
汇总看板专用统计接口（同步 SQLAlchemy）
====================
口径（用户最终确认）：
- 合同额：按"合同签订日期 c_g"的年份筛选；有 c_k 用 c_k，否则用 c_j 预算金额
- 市场部/测绘/勘察/设计/其他产值：按"项目承接年份 c_l"（编号截取）筛选
- 开票金额：按 project_ledger 里每笔开票的 occurred_at 年份
- 回款金额：按 project_ledger 里每笔回款的 occurred_at 年份
- 未签合同项目预算金额：按 c_l 年份 + c_f='未签订' 状态，SUM(c_j)
- 分包总欠款：FB 表 c_m 按 c_q 年份汇总
- 劳务分包欠款：FB 表 c_m 按 c_r 年份汇总
"""
from datetime import date
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..db import get_session
from ..models import business_tables, project_ledger as ledger_table
from ..security import require_user

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/summary")
def dashboard_summary(
    year: Optional[int] = Query(None, description="承接年份筛选，默认当前年"),
    sign_year: Optional[int] = Query(None, description="合同签订年份筛选"),
    client: Optional[str] = Query(None, description="甲方单位模糊匹配"),
    dept: Optional[str] = Query(None, description="执行部门"),
    invoice_month_from: Optional[str] = Query(None, description="开票年月起 YYYY-MM"),
    invoice_month_to: Optional[str] = Query(None, description="开票年月止 YYYY-MM"),
    payment_month_from: Optional[str] = Query(None, description="回款年月起 YYYY-MM"),
    payment_month_to: Optional[str] = Query(None, description="回款年月止 YYYY-MM"),
    db: Session = Depends(get_session),
    _user=Depends(require_user),
):
    """返回汇总看板所有指标"""
    cur_year = date.today().year
    eff_year = year if year is not None else cur_year  # 承接年份（默认当前年）
    # 签订年份：用户选了就用用户的；没选就跟承接年份走（避免切换承接年份时合同额不联动）
    eff_sign_year = sign_year if sign_year is not None else eff_year

    projects = business_tables()["projects"]
    fb = business_tables()["fb"]

    # ========== 公共 WHERE 条件 ==========
    proj_where = [projects.c.c_l == eff_year]
    if client:
        proj_where.append(projects.c.c_e.like(f"%{client}%"))
    if dept:
        proj_where.append(projects.c.c_bz == dept)

    # ========== 1. 合同额（按签订年份，默认当前年） ==========
    contract_where = [func.strftime("%Y", projects.c.c_g) == str(eff_sign_year)]
    if client:
        contract_where.append(projects.c.c_e.like(f"%{client}%"))
    if dept:
        contract_where.append(projects.c.c_bz == dept)

    q_k = db.scalar(
        select(func.coalesce(func.sum(projects.c.c_k), 0.0))
        .where(and_(*contract_where, projects.c.c_k.isnot(None)))
    )
    q_j = db.scalar(
        select(func.coalesce(func.sum(projects.c.c_j), 0.0))
        .where(and_(*contract_where, projects.c.c_k.is_(None)))
    )
    contract_amt = float(q_k or 0) + float(q_j or 0)

    # ========== 2. 产值类（按承接年份 c_l） ==========
    q_market = db.scalar(select(func.coalesce(func.sum(projects.c.c_u), 0.0)).where(and_(*proj_where)))
    q_survey = db.scalar(select(func.coalesce(func.sum(projects.c.c_w), 0.0)).where(and_(*proj_where)))
    q_geology = db.scalar(select(func.coalesce(func.sum(projects.c.c_y), 0.0)).where(and_(*proj_where)))  # 勘察
    q_design = db.scalar(select(func.coalesce(func.sum(projects.c.c_aa), 0.0)).where(and_(*proj_where)))
    q_other = db.scalar(select(func.coalesce(func.sum(projects.c.c_ac), 0.0)).where(and_(*proj_where)))

    # ========== 3. 开票/回款（按 ledger 明细） ==========
    ledger = ledger_table
    invoice_amt = 0.0
    payment_amt = 0.0
    invoice_by_month: Dict[str, float] = {}
    payment_by_month: Dict[str, float] = {}

    if ledger is not None:
        # 项目主表筛选（甲方、执行部门）的 project_id 子集
        proj_ids_subquery = select(projects.c.id).where(and_(*proj_where))

        # 开票（默认按当前自然年，用户选了月份范围则优先）
        inv_where = [ledger.c.type == "invoice"]
        if invoice_month_from:
            inv_where.append(ledger.c.occurred_at >= f"{invoice_month_from}-01")
        else:
            inv_where.append(ledger.c.occurred_at >= f"{cur_year}-01-01")
        if invoice_month_to:
            inv_where.append(ledger.c.occurred_at <= f"{invoice_month_to}-31")
        else:
            inv_where.append(ledger.c.occurred_at <= f"{cur_year}-12-31")
        if client or dept:
            inv_where.append(ledger.c.project_id.in_(proj_ids_subquery))

        rows = db.execute(
            select(ledger.c.occurred_at, ledger.c.amount).where(and_(*inv_where))
        ).all()
        for occ, amt in rows:
            if amt is None:
                continue
            invoice_amt += float(amt)
            if occ and len(str(occ)) >= 7:
                ym = str(occ)[:7]
                invoice_by_month[ym] = invoice_by_month.get(ym, 0) + float(amt)

        # 回款（默认按当前自然年，用户选了月份范围则优先）
        pay_where = [ledger.c.type == "payment"]
        if payment_month_from:
            pay_where.append(ledger.c.occurred_at >= f"{payment_month_from}-01")
        else:
            pay_where.append(ledger.c.occurred_at >= f"{cur_year}-01-01")
        if payment_month_to:
            pay_where.append(ledger.c.occurred_at <= f"{payment_month_to}-31")
        else:
            pay_where.append(ledger.c.occurred_at <= f"{cur_year}-12-31")
        if client or dept:
            pay_where.append(ledger.c.project_id.in_(proj_ids_subquery))

        rows = db.execute(
            select(ledger.c.occurred_at, ledger.c.amount).where(and_(*pay_where))
        ).all()
        for occ, amt in rows:
            if amt is None:
                continue
            payment_amt += float(amt)
            if occ and len(str(occ)) >= 7:
                ym = str(occ)[:7]
                payment_by_month[ym] = payment_by_month.get(ym, 0) + float(amt)

    # ========== 4. 未签合同项目预算金额 ==========
    unsigned_where = [projects.c.c_l == eff_year, projects.c.c_f == "未签订"]
    if client:
        unsigned_where.append(projects.c.c_e.like(f"%{client}%"))
    if dept:
        unsigned_where.append(projects.c.c_bz == dept)
    unsigned_budget = db.scalar(
        select(func.coalesce(func.sum(projects.c.c_j), 0.0)).where(and_(*unsigned_where))
    )

    # ========== 5. 分包欠款（FB 表） ==========
    fb_subcontract = db.scalar(
        select(func.coalesce(func.sum(fb.c.c_m), 0.0)).where(fb.c.c_q == eff_year)
    )
    fb_labor = db.scalar(
        select(func.coalesce(func.sum(fb.c.c_m), 0.0)).where(fb.c.c_r == eff_year)
    )

    return {
        "year": eff_year,
        "sign_year": eff_sign_year,
        "client": client,
        "dept": dept,
        "metrics": {
            "contract_amt": round(contract_amt, 2),
            "market_output": round(float(q_market or 0), 2),
            "survey_output": round(float(q_survey or 0), 2),
            "investigate_output": round(float(q_geology or 0), 2),
            "design_output": round(float(q_design or 0), 2),
            "other_output": round(float(q_other or 0), 2),
            "invoice_amt": round(invoice_amt, 2),
            "payment_amt": round(payment_amt, 2),
            "unsigned_budget": round(float(unsigned_budget or 0), 2),
            "subcontract_debt": round(float(fb_subcontract or 0), 2),
            "labor_debt": round(float(fb_labor or 0), 2),
        },
        "invoice_by_month": invoice_by_month,
        "payment_by_month": payment_by_month,
    }


@router.get("/filters")
def dashboard_filters(
    db: Session = Depends(get_session),
    _user=Depends(require_user),
):
    """返回筛选维度的可选值"""
    projects = business_tables()["projects"]

    clients = db.execute(
        select(projects.c.c_e).where(projects.c.c_e.isnot(None)).distinct()
    ).all()
    client_list = sorted({r[0] for r in clients if r[0]})

    depts = db.execute(
        select(projects.c.c_bz).where(projects.c.c_bz.isnot(None)).distinct()
    ).all()
    dept_list = sorted({r[0] for r in depts if r[0]})

    years = db.execute(
        select(projects.c.c_l).where(projects.c.c_l.isnot(None)).distinct()
    ).all()
    year_list = sorted({int(r[0]) for r in years if r[0]}, reverse=True)

    return {
        "clients": client_list,
        "depts": dept_list,
        "years": year_list,
    }


@router.get("/ranking")
def dashboard_ranking(
    year: Optional[int] = Query(None, description="承接年份筛选，默认当前年"),
    sign_year: Optional[int] = Query(None, description="合同签订年份筛选"),
    client: Optional[str] = Query(None, description="甲方单位模糊匹配"),
    dept: Optional[str] = Query(None, description="执行部门"),
    metric: str = Query("contract", description="排名指标：contract合同额 / market市场部产值 / invoice开票 / payment回款"),
    top_n: int = Query(10, description="返回前N名"),
    db: Session = Depends(get_session),
    _user=Depends(require_user),
):
    """按发包单位维度排名"""
    cur_year = date.today().year
    eff_year = year if year is not None else cur_year
    # 签订年份：用户选了用用户的，没选就跟承接年份一致
    eff_sign_year = sign_year if sign_year is not None else eff_year

    projects = business_tables()["projects"]

    # 基础 WHERE：承接年份 + 甲方/部门
    where = [projects.c.c_l == eff_year]
    if client:
        where.append(projects.c.c_e.like(f"%{client}%"))
    if dept:
        where.append(projects.c.c_bz == dept)

    if metric == "contract":
        # 合同额按签订年份
        where.append(func.strftime("%Y", projects.c.c_g) == str(eff_sign_year))
        col = func.coalesce(projects.c.c_k, projects.c.c_j)
    elif metric == "market":
        col = projects.c.c_u
    elif metric == "invoice":
        # 开票需要 JOIN ledger，简化为按 project_id 汇总后映射到 client
        rows = db.execute(
            select(projects.c.c_e, func.coalesce(func.sum(ledger_table.c.amount), 0.0))
            .join(ledger_table, ledger_table.c.project_id == projects.c.id)
            .where(and_(*where, ledger_table.c.type == "invoice",
                         ledger_table.c.occurred_at >= f"{cur_year}-01-01",
                         ledger_table.c.occurred_at <= f"{cur_year}-12-31"))
            .group_by(projects.c.c_e)
            .order_by(func.sum(ledger_table.c.amount).desc())
            .limit(top_n)
        ).all()
        return {"categories": [r[0] or "(空)" for r in rows], "values": [round(float(r[1] or 0), 2) for r in rows], "metric": metric}
    elif metric == "payment":
        rows = db.execute(
            select(projects.c.c_e, func.coalesce(func.sum(ledger_table.c.amount), 0.0))
            .join(ledger_table, ledger_table.c.project_id == projects.c.id)
            .where(and_(*where, ledger_table.c.type == "payment",
                         ledger_table.c.occurred_at >= f"{cur_year}-01-01",
                         ledger_table.c.occurred_at <= f"{cur_year}-12-31"))
            .group_by(projects.c.c_e)
            .order_by(func.sum(ledger_table.c.amount).desc())
            .limit(top_n)
        ).all()
        return {"categories": [r[0] or "(空)" for r in rows], "values": [round(float(r[1] or 0), 2) for r in rows], "metric": metric}
    else:
        col = projects.c.c_k

    rows = db.execute(
        select(projects.c.c_e, func.coalesce(func.sum(col), 0.0))
        .where(and_(*where))
        .group_by(projects.c.c_e)
        .order_by(func.sum(col).desc())
        .limit(top_n)
    ).all()
    return {"categories": [r[0] or "(空)" for r in rows], "values": [round(float(r[1] or 0), 2) for r in rows], "metric": metric}
