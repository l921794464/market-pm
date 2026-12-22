from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from openpyxl.utils import get_column_letter
from sqlalchemy import Float, cast, func, select

from ..db import get_session
from ..derived import year_of
from ..meta import field_map, get_meta, get_sheet
from ..models import business_tables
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
    years = list(range(2006, 2036))
    data = {y: {c["field"]: 0.0 for c in sheet["columns"]} for y in years}
    for y in years:
        data[y]["c_a"] = y
        data[y]["c_c"] = None
        data[y]["c_k"] = None
    for row in main_rows:
        y1 = row.get("c_l")
        y2 = row.get("c_m")
        if y1 in data:
            data[y1]["c_b"] += row.get("c_k") or 0
            data[y1]["c_d"] += row.get("c_u") or 0
        if y2 in data:
            for f in ("c_e", "c_f", "c_g", "c_h"):
                pass
            data[y2]["c_e"] += row.get("c_w") or 0
            data[y2]["c_f"] += row.get("c_y") or 0
            data[y2]["c_g"] += row.get("c_aa") or 0
            data[y2]["c_h"] += row.get("c_ac") or 0
            data[y2]["c_l"] += row.get("c_j") or 0
        for p in projects.get("pairs", []):
            inv_date = row.get(p.get("invoice_date_field"))
            inv_year = year_of(inv_date)
            if inv_year in data:
                amt = row.get(p.get("invoice_amount_field")) or 0
                data[inv_year]["c_i"] += amt
                letter = get_column_letter(16 + (p["n"] - 1))  # P..
                data[inv_year][f"c_{letter.lower()}"] += amt
            pay_date = row.get(p.get("payment_date_field"))
            pay_year = year_of(pay_date)
            if pay_year in data:
                amt = row.get(p.get("payment_amount_field")) or 0
                data[pay_year]["c_j"] += amt
                letter = get_column_letter(27 + (p["n"] - 1))  # AA..
                data[pay_year][f"c_{letter.lower()}"] += amt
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
    return {"columns": sheet["columns"], "rows": rows, "totals": totals, "years": years}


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
