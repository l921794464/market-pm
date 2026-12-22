"""开票回款明细表路由"""
from datetime import datetime
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_session
from ..models import project_ledger, business_tables
from ..derived import compute_projects

router = APIRouter(prefix="/api/projects", tags=["ledger"])


class LedgerIn(BaseModel):
    type: str            # invoice | payment
    amount: Optional[float] = None
    occurred_at: Optional[str] = None
    note: Optional[str] = None


class LedgerOut(LedgerIn):
    id: int
    project_id: int
    year: Optional[int] = None


def _row_to_dict(row) -> dict:
    """把 SQLAlchemy Row 转成 dict"""
    return dict(row._mapping)


def _recalc_project_totals(db: Session, project_id: int):
    """明细变更后，重算 projects 主表的 c_n/c_o/c_p/c_q/c_r 缓存列"""
    pt = business_tables().get("projects")
    if pt is None:
        return

    row = db.execute(select(pt).where(pt.c.id == project_id)).fetchone()
    if row is None:
        return
    values = {c.name: row[c.name] for c in pt.columns}

    ledger_rows = db.execute(
        select(project_ledger).where(project_ledger.c.project_id == project_id)
    ).all()
    ledger_dicts = [
        {"type": r._mapping["type"], "amount": r._mapping["amount"], "occurred_at": r._mapping["occurred_at"]}
        for r in ledger_rows
    ]

    derived = compute_projects(values, pairs=[], ledger_rows=ledger_dicts)
    update_fields = {k: v for k, v in derived.items() if k in ("c_n", "c_o", "c_p", "c_q", "c_r")}
    if update_fields:
        update_fields["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        db.execute(pt.update().where(pt.c.id == project_id).values(**update_fields))
    db.commit()


@router.get("/{project_id}/ledger", response_model=List[LedgerOut])
def list_ledger(project_id: int, db: Session = Depends(get_session)):
    rows = db.execute(
        select(project_ledger)
        .where(project_ledger.c.project_id == project_id)
        .order_by(project_ledger.c.type, project_ledger.c.occurred_at)
    ).all()
    return [LedgerOut(**_row_to_dict(r)) for r in rows]


@router.post("/{project_id}/ledger", response_model=LedgerOut)
def add_ledger(project_id: int, body: LedgerIn, db: Session = Depends(get_session)):
    if body.type not in ("invoice", "payment"):
        raise HTTPException(400, "type 必须是 invoice 或 payment")
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    year = None
    if body.occurred_at and len(body.occurred_at) >= 4:
        try:
            year = int(body.occurred_at[:4])
        except ValueError:
            pass
    result = db.execute(project_ledger.insert().values(
        project_id=project_id, sheet_key="projects",
        type=body.type, amount=body.amount,
        occurred_at=body.occurred_at, year=year,
        note=body.note, created_at=now, updated_at=now,
    ))
    db.commit()
    new_id = result.lastrowid
    _recalc_project_totals(db, project_id)
    return LedgerOut(id=new_id, project_id=project_id, type=body.type,
                     amount=body.amount, occurred_at=body.occurred_at,
                     note=body.note, year=year)


@router.delete("/ledger/{ledger_id}")
def delete_ledger(ledger_id: int, db: Session = Depends(get_session)):
    row = db.execute(
        select(project_ledger).where(project_ledger.c.id == ledger_id)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "明细不存在")
    project_id = row._mapping["project_id"]
    db.execute(project_ledger.delete().where(project_ledger.c.id == ledger_id))
    db.commit()
    _recalc_project_totals(db, project_id)
    return {"ok": True}
