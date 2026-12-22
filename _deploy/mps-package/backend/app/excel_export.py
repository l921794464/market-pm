import os
import tempfile
from copy import copy
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import CellIsRule, FormulaRule, Rule
from openpyxl.formula.translate import Translator
from openpyxl.styles.differential import DifferentialStyle
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import select

from .config import DATA_DIR
from .derived import compute_row, to_date_iso
from .meta import get_meta
from .models import business_tables, cell_comments, get_settings
from .template_builder import ensure_export_template

EXPORT_DIR = DATA_DIR / "exports"
EXPORT_DIR.mkdir(parents=True, exist_ok=True)

RED_FONT = Font(color="FF9C0006")
RED_FILL = PatternFill(bgColor="FFFFC7CE", fill_type="solid")
DXF = DifferentialStyle(font=RED_FONT, fill=RED_FILL)

LIST_RULES = {
    "合同状态": '"已签订,未签订,已寄出"',
    "项目情况": '"正常,销项"',
    "合同是否签订": '"是,否"',
    "合同是否存档": '"是,否"',
    "是否收到委托书": '"是,否"',
    "是否联营": '"是,否"',
    "是否下达委托书": '"是,否"',
}


def _cell_value(col: Dict[str, Any], value: Any):
    if value is None or value == "":
        return None
    t = col["type"]
    if t == "date":
        iso = to_date_iso(value)
        if iso:
            try:
                return datetime.strptime(iso, "%Y-%m-%d").date()
            except ValueError:
                return None
        return None
    if t == "number":
        try:
            return float(value)
        except Exception:
            return None
    if t == "year":
        try:
            return int(float(value))
        except Exception:
            return None
    text = str(value)
    if text.startswith("="):
        text = "'" + text
    return text


def _sum_formula(pairs: List[Dict[str, Any]], kind: str, row: int) -> str:
    letters = [p.get(f"{kind}_amount_letter") for p in pairs if p.get(f"{kind}_amount_letter")]
    if not letters:
        return "0"
    return "+".join(f"{l}{row}" for l in letters)


def build_formula(sheet: Dict[str, Any], col: Dict[str, Any], row: int, settings: Dict[str, str]) -> Optional[str]:
    key = sheet["key"]
    pairs = sheet.get("pairs", [])
    field = col["field"]
    f = field[2:].upper()
    if key == "projects":
        root = (settings.get("unc_root") or "").rstrip("\\/")
        mapping = {
            "c_h": f'=IF(A{row}="","","\\"&MID(A{row},5,4)&"年项目资料"&"\\"&MID(A{row},5,8)&"  "&D{row})',
            "c_i": f'=IF(A{row}="","",HYPERLINK("{root}"&H{row},"点击打开"))',
            "c_l": f'=IF(G{row}="","",YEAR(G{row}))',
            "c_m": f"=MID(A{row},5,4)",
            "c_n": "=" + _sum_formula(pairs, "invoice", row),
            "c_o": "=" + _sum_formula(pairs, "payment", row),
            "c_p": f'=IF(S{row}="销项",0,K{row}-O{row})',
            "c_q": f'=IF(K{row}="","",IF(K{row}=(0),"0%",P{row}/K{row}))',
            "c_r": f'=IF(S{row}="销项",0,IF((N{row}-O{row})<0,0,N{row}-O{row}))',
            "c_u": f'=IF(K{row}="",J{row},K{row}*T{row})',
            "c_w": f"=U{row}*V{row}",
            "c_y": f"=U{row}*X{row}",
            "c_aa": f"=U{row}*Z{row}",
            "c_ac": f"=U{row}*AB{row}",
        }
        if field in mapping:
            return mapping[field]
        for p in pairs:
            if p.get("invoice_year_field") == field and p.get("invoice_date_letter"):
                d = f"{p['invoice_date_letter']}{row}"
                return f'=IF({d}="","",YEAR({d}))'
            if p.get("payment_year_field") == field and p.get("payment_date_letter"):
                d = f"{p['payment_date_letter']}{row}"
                return f'=IF({d}="","",YEAR({d}))'
    elif key == "fb":
        mapping = {
            "c_j": "=" + _sum_formula(pairs, "invoice", row),
            "c_k": "=" + _sum_formula(pairs, "payment", row),
            "c_l": f"=J{row}-K{row}",
            "c_m": f"=I{row}-K{row}",
            "c_n": f"=IF((I{row}=0),0,M{row}/I{row})",
            "c_p": f'=IF(I{row}="",H{row},I{row})',
            "c_q": f"=MID(A{row},1,4)",
            "c_r": f'=IF((T{row}="否"),MID(A{row},1,4),)',
        }
        if field in mapping:
            return mapping[field]
    elif key == "multi":
        mapping = {
            "c_i": "=" + _sum_formula(pairs, "invoice", row),
            "c_j": "=" + _sum_formula(pairs, "payment", row),
            "c_k": f"=I{row}-J{row}",
            "c_l": f"=H{row}-J{row}",
            "c_m": f'=IF(H{row}=(0),"",L{row}/H{row})',
        }
        if field in mapping:
            return mapping[field]
    proto = col.get("formula_proto")
    if proto:
        try:
            return Translator(proto, origin=f"{col['letter']}2").translate_formula(f"{col['letter']}{row}")
        except Exception:
            return None
    return None


def _add_formats(ws, sheet: Dict[str, Any], last_row: int):
    last = max(last_row, 2)
    if sheet["key"] == "projects":
        ws.conditional_formatting.add(f"I2:I{last}", Rule(type="duplicateValues", dxf=DXF))
        ws.conditional_formatting.add(f"R2:R{last}", CellIsRule(operator="greaterThan", formula=["0"], stopIfTrue=False, font=RED_FONT, fill=RED_FILL))
        ws.conditional_formatting.add(f"S2:S{last}", FormulaRule(formula=[f'NOT(ISERROR(SEARCH("销项",S2)))'], font=RED_FONT, fill=RED_FILL))
    elif sheet["key"] == "fb":
        ws.conditional_formatting.add(f"L2:L{last}", CellIsRule(operator="greaterThan", formula=["0"], font=RED_FONT, fill=RED_FILL))

    for col in sheet["columns"]:
        if not col["editable"]:
            continue
        rng = f"{col['letter']}2:{col['letter']}{last}"
        if col["type"] == "date":
            dv = DataValidation(type="date", operator="between", formula1="DATE(1900,1,1)", formula2="DATE(2100,12,31)", allow_blank=True)
            dv.add(rng)
            ws.add_data_validation(dv)
        elif col["type"] in ("number", "year"):
            dv = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", allow_blank=True)
            dv.add(rng)
            ws.add_data_validation(dv)
        elif col["header"] in LIST_RULES:
            dv = DataValidation(type="list", formula1=LIST_RULES[col["header"]], allow_blank=True)
            dv.add(rng)
            ws.add_data_validation(dv)
        elif col["header"].startswith("是否") and "报奖" not in col["header"]:
            dv = DataValidation(type="list", formula1='"是,否"', allow_blank=True)
            dv.add(rng)
            ws.add_data_validation(dv)


def _differs(stored, expected) -> bool:
    if stored is None and expected is None:
        return False
    if isinstance(stored, (int, float)) and isinstance(expected, (int, float)):
        return abs(float(stored) - float(expected)) > 0.01
    return str(stored) != str(expected)


def export_workbook(db, settings: Dict[str, str]) -> Path:
    meta = get_meta()
    tables = business_tables()
    template = ensure_export_template()
    wb = load_workbook(template, data_only=False)
    for sheet in meta["sheets"]:
        if not sheet["table"]:
            continue
        ws = wb[sheet["excel_name"]]
        rows = [dict(r) for r in db.execute(select(tables[sheet["key"]]).order_by(tables[sheet["key"]].c.id)).mappings()]
        proto_height = ws.row_dimensions[2].height
        proto_styles = {c["letter"]: copy(ws.cell(row=2, column=idx + 1)._style) for idx, c in enumerate(sheet["columns"])}
        for r, row in enumerate(rows, start=2):
            for idx, col in enumerate(sheet["columns"], start=1):
                cell = ws.cell(row=r, column=idx)
                if col["editable"]:
                    cell.value = _cell_value(col, row.get(col["field"]))
                else:
                    calc = compute_row(sheet, row)
                    stored = row.get(col["field"])
                    expected = calc.get(col["field"])
                    if col["type"] in ("number", "year") and stored is not None and _differs(stored, expected):
                        cell.value = _cell_value(col, stored)
                    else:
                        cell.value = build_formula(sheet, col, r, settings)
                cell._style = copy(proto_styles[col["letter"]])
            if proto_height:
                ws.row_dimensions[r].height = proto_height
        last_row = len(rows) + 1
        last_col = sheet["columns"][-1]["letter"]
        ws.auto_filter.ref = f"A1:{last_col}{max(last_row, 2)}"
        _add_formats(ws, sheet, max(last_row, 2))
        ws.freeze_panes = "C2"
    # comments
    for sheet in meta["sheets"]:
        if not sheet["table"]:
            continue
        rows = [dict(r) for r in db.execute(select(tables[sheet["key"]]).order_by(tables[sheet["key"]].c.id)).mappings()]
        row_index = {}
        for idx, row in enumerate(rows, start=2):
            key = row.get(sheet["key_field"])
            if key is not None:
                row_index.setdefault(str(key), idx)
        comments = db.execute(select(cell_comments).where(cell_comments.c.sheet_key == sheet["key"])).mappings()
        ws = wb[sheet["excel_name"]]
        letter_index = {c["letter"]: i + 1 for i, c in enumerate(sheet["columns"])}
        for c in comments:
            r = row_index.get(str(c["record_key"]))
            ci = letter_index.get(c["column_letter"])
            if not r or not ci:
                continue
            cell = ws.cell(row=r, column=ci)
            cm = Comment(c["text"] or "", c["author"] or "")
            cm.width = 240
            cm.height = 90
            cell.comment = cm
    wb.calculation.fullCalcOnLoad = True
    filename = f"市场部项目统计总表_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    out = EXPORT_DIR / filename
    wb.save(out)
    check = load_workbook(out, read_only=True)
    expected = ["项目统计总表", "FB-技术服务统计", "多子项合同统计表", "历年统计！", "Sheet1"]
    for name in expected:
        if name not in check.sheetnames:
            raise RuntimeError(f"导出校验失败：缺少工作表 {name}")
    check.close()
    return out
