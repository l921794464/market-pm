from typing import Any, Dict, List, Optional
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from openpyxl.utils import get_column_letter
from sqlalchemy import Float, cast, func, select

from ..db import get_session
from ..derived import year_of
from ..meta import field_map, get_meta, get_sheet
from ..models import business_tables, project_ledger as ledger_table
from ..schemas import FilterIn, StatsDistributionIn, StatsGroupIn, StatsSummaryIn
from ..security import require_user
from .records import apply_filters

router = APIRouter(prefix="/api/stats", tags=["stats"])


def _sheet(key: str):
    try:
        s = get_sheet(key)
    except KeyError:
        raise HTTPException(404, "工作表不存在")
    if not s["table"]:
        raise HTTPException(400, "不支持该工作表")
    return s


def _metric_label(sheet, field):
    if field == "count":
        return "记录数"
    for m in sheet.get("metrics", []):
        if m["field"] == field:
            return m["label"]
    fm = field_map(sheet)
    return fm[field]["header"] if field in fm else field


def _aggregate(db, sheet, filters, metrics):
    table = business_tables()[sheet["key"]]
    exprs = [func.count().label("count")]
    for m in metrics:
        if m in table.c:
            exprs.append(func.sum(cast(table.c[m], Float)).label(m))
    stmt = select(*exprs).select_from(table)
    stmt = apply_filters(stmt, table, sheet, filters)
    row = db.execute(stmt).mappings().first()
    return {k: float(v or 0) for k, v in dict(row).items()} if row else {}


@router.get("/overview")
def overview(sheet_key: str = "projects", db=Depends(get_session), user=Depends(require_user)):
    sheet = _sheet(sheet_key)
    metrics = [m["field"] for m in sheet.get("metrics", [])]
    return {"sheet": sheet_key, "metrics": _aggregate(db, sheet, [], metrics)}


@router.post("/group")
def group_stats(body: StatsGroupIn, db=Depends(get_session), user=Depends(require_user)):
    sheet = _sheet(body.sheet)
    table = business_tables()[body.sheet]
    fm = field_map(sheet)
    groups = [g for g in body.group_by if g in table.c and g in fm][:2]
    if not groups:
        raise HTTPException(400, "分组字段不合法")
    metrics = [m for m in body.metrics if m in table.c]
    exprs = [table.c[g].label(g) for g in groups] + [func.count().label("count")]
    for m in metrics:
        exprs.append(func.sum(cast(table.c[m], Float)).label(m))
    stmt = select(*exprs).group_by(*[table.c[g] for g in groups])
    stmt = apply_filters(stmt, table, sheet, body.filters)
    rows = [dict(r) for r in db.execute(stmt).mappings()]
    metric_labels = {m: _metric_label(sheet, m) for m in metrics}
    if body.top_n:
        sort_key = metrics[0] if metrics else "count"
        rows.sort(key=lambda r: r.get(sort_key) or 0, reverse=True)
        rows = rows[:body.top_n]
    return {
        "group_by": groups,
        "group_labels": [fm[g]["header"] for g in groups],
        "metrics": metrics,
        "metric_labels": metric_labels,
        "rows": rows,
    }


def _distribution(db, sheet, column, metric, filters, top_n=None):
    table = business_tables()[sheet["key"]]
    if column not in table.c:
        return {"categories": [], "values": [], "total": 0}
    value_expr = func.count().label("value") if not metric or metric not in table.c else func.sum(cast(table.c[metric], Float)).label("value")
    stmt = select(table.c[column].label("name"), value_expr).group_by(table.c[column])
    stmt = apply_filters(stmt, table, sheet, filters)
    rows = [dict(r) for r in db.execute(stmt).mappings()]
    rows = [r for r in rows if r["name"] not in (None, "")]
    rows.sort(key=lambda r: r["value"] or 0, reverse=True)
    total = sum(r["value"] or 0 for r in rows)
    if top_n and len(rows) > top_n:
        head = rows[:top_n]
        rest = sum(r["value"] or 0 for r in rows[top_n:])
        if rest:
            head.append({"name": "其他", "value": rest})
        rows = head
    return {
        "categories": [str(r["name"]) for r in rows],
        "values": [float(r["value"] or 0) for r in rows],
        "total": float(total),
        "labels": [str(r["name"]) for r in rows],
    }


@router.post("/distribution")
def distribution(body: StatsDistributionIn, db=Depends(get_session), user=Depends(require_user)):
    sheet = _sheet(body.sheet)
    return _distribution(db, sheet, body.column, body.metric, body.filters, body.top_n)


def _yearly(db) -> Dict[str, Any]:
    meta = get_meta()
    sheet = meta["by_key"]["yearly"]
    projects = get_sheet("projects")
    fb = get_sheet("fb")
    main_table = business_tables()["projects"]
    fb_table = business_tables()["fb"]
    main_rows = [dict(r) for r in db.execute(select(main_table)).mappings()]
    fb_rows = [dict(r) for r in db.execute(select(fb_table)).mappings()]

    # ===== 动态年份：从数据库实际数据中提取所有不重复的年份 =====
    year_set = set()
    # 1. projects.c_l（承接年份）
    for row in main_rows:
        y = row.get("c_l")
        if y:
            try:
                year_set.add(int(y))
            except (ValueError, TypeError):
                pass
        # 2. 开票/回款明细的年份（从 ledger 表）
        inv_date = row.get("c_g")
        if inv_date:
            try:
                year_set.add(int(str(inv_date)[:4]))
            except (ValueError, TypeError):
                pass
    # 3. FB 表的 c_q / c_r（分包欠款年份）
    for row in fb_rows:
        for f in ("c_q", "c_r"):
            y = row.get(f)
            if y:
                try:
                    year_set.add(int(y))
                except (ValueError, TypeError):
                    pass
    # 4. project_ledger 表的 occurred_at 年份
    ledger_rows = db.execute(select(ledger_table.c.occurred_at)).all()
    for (occ,) in ledger_rows:
        if occ and len(str(occ)) >= 4:
            try:
                year_set.add(int(str(occ)[:4]))
            except (ValueError, TypeError):
                pass

    # 按时间排序
    years = sorted(year_set)
    if not years:
        years = [date.today().year]  # 兜底：至少有当前年

    data = {y: {c["field"]: 0.0 for c in sheet["columns"]} for y in years}
    for y in years:
        data[y]["c_a"] = y
        data[y]["c_c"] = None
        data[y]["c_k"] = None
    for row in main_rows:
        # 承接年份分组（产值类、未签预算）
        y1 = row.get("c_l")
        if y1 in data:
            data[y1]["c_d"] += row.get("c_u") or 0
            # 产值类（原来按 c_m，现在 c_m 已删除，统一按 c_l 承接年份）
            data[y1]["c_e"] += row.get("c_w") or 0
            data[y1]["c_f"] += row.get("c_y") or 0
            data[y1]["c_g"] += row.get("c_aa") or 0
            data[y1]["c_h"] += row.get("c_ac") or 0
            data[y1]["c_l"] += row.get("c_j") or 0
        # 合同额 c_b：按【签订年份 c_g】归集，与看板口径一致（c_k 空则用 c_j 兜底）
        sign_date = row.get("c_g")
        if sign_date and len(str(sign_date)) >= 4:
            try:
                y_sign = int(str(sign_date)[:4])
                if y_sign in data:
                    ck = row.get("c_k")
                    cj = row.get("c_j") or 0
                    data[y_sign]["c_b"] += float(ck) if ck is not None else float(cj or 0)
            except (ValueError, TypeError):
                pass

    # ===== 开票/回款：从 project_ledger 表按年份统计 =====
    if ledger_table is not None:
        ledger_rows = db.execute(
            select(ledger_table.c.type, ledger_table.c.year, func.sum(ledger_table.c.amount))
            .group_by(ledger_table.c.type, ledger_table.c.year)
        ).all()
        for (ltype, lyear, lsum) in ledger_rows:
            if lyear in data:
                if ltype == "invoice":
                    data[lyear]["c_i"] += float(lsum or 0)
                elif ltype == "payment":
                    data[lyear]["c_j"] += float(lsum or 0)
    for row in fb_rows:
        y1 = row.get("c_q")
        if y1 in data:
            data[y1]["c_m"] += row.get("c_m") or 0
        y2 = row.get("c_r")
        if y2 in data:
            data[y2]["c_n"] += row.get("c_m") or 0
    rows = []
    for y in years:
        r = data[y]
        r["c_a"] = y
        rows.append(r)
    totals = {}
    for c in sheet["columns"]:
        f = c["field"]
        if f in ("c_a", "c_c", "c_k"):
            continue
        totals[f] = sum((r.get(f) or 0) for r in rows)
    totals["c_a"] = "合计"

    # 裁剪列：只保留 A(年份)~N(劳务分包欠款)，移除 K(合同总数量) 和 O 及之后所有列
    KEEP_FIELDS = ["c_a", "c_b", "c_d", "c_e", "c_f", "c_g", "c_h", "c_i", "c_j", "c_l", "c_m", "c_n"]
    trimmed_columns = [c for c in sheet["columns"] if c["field"] in KEEP_FIELDS]
    trimmed_rows = [{f: r.get(f) for f in KEEP_FIELDS} for r in rows]

    return {"columns": trimmed_columns, "rows": trimmed_rows, "totals": totals, "years": years}


@router.get("/yearly")
def yearly(db=Depends(get_session), user=Depends(require_user)):
    data = _yearly(db)
    rows = data["rows"]
    series = {
        "contract": [r.get("c_b") or 0 for r in rows],
        "invoice": [r.get("c_i") or 0 for r in rows],
        "payment": [r.get("c_j") or 0 for r in rows],
        "market_output": [r.get("c_d") or 0 for r in rows],
        "survey": [r.get("c_e") or 0 for r in rows],
        "geology": [r.get("c_f") or 0 for r in rows],
        "design": [r.get("c_g") or 0 for r in rows],
        "other": [r.get("c_h") or 0 for r in rows],
        "budget": [r.get("c_l") or 0 for r in rows],
        "sub_arrears": [r.get("c_m") or 0 for r in rows],
        "labor_arrears": [r.get("c_n") or 0 for r in rows],
    }
    data["series"] = series
    return data


@router.get("/trend")
def trend(sheet_key: str = "projects", metric: str = "c_k", db=Depends(get_session), user=Depends(require_user)):
    sheet = _sheet(sheet_key)
    table = business_tables()[sheet_key]
    year_field = "c_l" if sheet_key == "projects" else "c_q"
    if year_field not in table.c or metric not in table.c:
        raise HTTPException(400, "字段不合法")
    stmt = select(table.c[year_field].label("year"), func.sum(cast(table.c[metric], Float)).label("value")).group_by(table.c[year_field])
    rows = [dict(r) for r in db.execute(stmt).mappings() if r["year"]]
    rows.sort(key=lambda r: int(r["year"]))
    return {"categories": [str(r["year"]) for r in rows], "values": [float(r["value"] or 0) for r in rows], "label": _metric_label(sheet, metric)}


@router.post("/summary")
def summary(body: StatsSummaryIn, db=Depends(get_session), user=Depends(require_user)):
    sheet = _sheet(body.sheet)
    metrics = [m["field"] for m in sheet.get("metrics", [])]
    kpi = _aggregate(db, sheet, body.filters, metrics)
    charts = []
    for cfg in sheet.get("charts", []):
        dist = _distribution(db, sheet, cfg["dimension"], cfg.get("metric"), body.filters, cfg.get("top_n") or body.top_n)
        charts.append({
            "key": cfg["key"], "title": cfg["title"], "type": cfg["type"],
            "categories": dist["categories"], "values": dist["values"],
            "metric": cfg.get("metric"), "metric_label": _metric_label(sheet, cfg.get("metric") or ""),
        })
    trend_series = None
    if body.sheet == "projects":
        y = _yearly(db)
        rows = y["rows"]
        trend_series = {
            "categories": [str(r["c_a"]) for r in rows],
            "contract": [r.get("c_b") or 0 for r in rows],
            "invoice": [r.get("c_i") or 0 for r in rows],
            "payment": [r.get("c_j") or 0 for r in rows],
        }
    elif body.sheet == "fb":
        table = business_tables()["fb"]
        stmt = select(table.c.c_q.label("y"), func.sum(cast(table.c.c_j, Float)).label("i"), func.sum(cast(table.c.c_k, Float)).label("p")).group_by(table.c.c_q)
        rows = [dict(r) for r in db.execute(stmt).mappings() if r["y"]]
        rows.sort(key=lambda r: int(r["y"]))
        trend_series = {
            "categories": [str(r["y"]) for r in rows],
            "invoice": [float(r["i"] or 0) for r in rows],
            "payment": [float(r["p"] or 0) for r in rows],
        }
    return {"kpi": kpi, "charts": charts, "trend": trend_series, "metrics": sheet.get("metrics", [])}
