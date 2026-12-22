import json
import os
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional

from openpyxl.utils.datetime import from_excel

from .config import DEFAULT_UNC_ROOT


def is_blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def to_number(v: Any) -> Optional[float]:
    if is_blank(v):
        return None
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "").replace("，", "").replace(" ", "")
    if s in ("", "-", "—", "/"):
        return None
    pct = s.endswith("%") or s.endswith("％")
    if pct:
        s = s[:-1]
    try:
        n = float(s)
    except ValueError:
        return None
    return n / 100 if pct else n


def to_text(v: Any) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat(timespec="seconds")
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    return s if s else None


def to_date_iso(v: Any) -> Optional[str]:
    if is_blank(v):
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (int, float)):
        try:
            dt = from_excel(v)
            if isinstance(dt, datetime):
                return dt.date().isoformat()
            return dt.isoformat()
        except Exception:
            return None
    s = str(v).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def year_of(v: Any) -> Optional[int]:
    if is_blank(v):
        return None
    if isinstance(v, (datetime, date)):
        return v.year
    s = str(v).strip()
    if not s:
        return None
    try:
        return datetime.strptime(s[:10], "%Y-%m-%d").year
    except ValueError:
        pass
    try:
        return datetime.strptime(s, "%Y/%m/%d").year
    except ValueError:
        return None


def mid(text: Any, start: int, length: int) -> Optional[str]:
    if text is None:
        return None
    s = str(text)
    if start < 1 or start > len(s):
        return ""
    return s[start - 1:start - 1 + length]


def _year_digits(text: Any, start: int, length: int) -> Optional[int]:
    s = mid(text, start, length)
    if s and s.isdigit():
        return int(s)
    return None


def _sum(values: Dict[str, Any], fields: Iterable[str]) -> float:
    total = 0.0
    for f in fields:
        n = to_number(values.get(f))
        if n is not None:
            total += n
    return total


LEDGER_EXTRA_FIELD = "ledger_extra"


def ledger_extra_rows(values: Dict[str, Any]) -> List[Dict[str, Any]]:
    """解析动态明细（超出模板固定列数的记录）。"""
    raw = values.get(LEDGER_EXTRA_FIELD)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except Exception:
            return []
    if isinstance(raw, list):
        return [r for r in raw if isinstance(r, dict)]
    return []


def _extra_sum(rows: List[Dict[str, Any]], key: str) -> float:
    total = 0.0
    for r in rows:
        n = to_number(r.get(key))
        if n is not None:
            total += n
    return total


def folder_rel_path(code: Any, name: Any) -> str:
    """相对资料路径：{年份}年项目资料\\{编号后8位}␣␣{项目名称}（编号与名称之间固定两个空格）"""
    code = to_text(code) or ""
    name = to_text(name) or ""
    year = code[4:8] if len(code) >= 8 else ""
    short = code[4:12] if len(code) >= 12 else code[4:]
    return f"{year}年项目资料\\{short}  {name}"


def folder_path_value(code: Any, name: Any, settings: Optional[Dict[str, str]] = None) -> str:
    root = ((settings or {}).get("unc_root") or DEFAULT_UNC_ROOT).rstrip("\\/")
    rel = folder_rel_path(code, name)
    return os.path.normpath(root + "\\" + rel) if root else rel


def compute_projects(
    values: Dict[str, Any],
    pairs: List[Dict[str, Any]],
    settings: Optional[Dict[str, str]] = None,
    ledger_rows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    ledger_rows: 从 project_ledger 表查出的该项目全部明细行，格式：
        [{"type": "invoice", "amount": 100.0, "occurred_at": "2026-01-01"}, ...]
    如果未提供（兼容老路径），回退到从宽列求和 + ledger_extra JSON。
    """
    out: Dict[str, Any] = {}
    code = to_text(values.get("c_a")) or ""
    name = to_text(values.get("c_d")) or ""
    contract = to_number(values.get("c_k"))
    budget = to_number(values.get("c_j"))
    ratio = to_number(values.get("c_t"))
    status = to_text(values.get("c_s"))

    if ledger_rows is not None:
        # 新路径：从明细表汇总
        invoice = sum(to_number(r.get("amount")) or 0.0 for r in ledger_rows if r.get("type") == "invoice")
        payment = sum(to_number(r.get("amount")) or 0.0 for r in ledger_rows if r.get("type") == "payment")
    else:
        # 兼容老路径（导入 Excel 时用，宽列还在）
        extras = ledger_extra_rows(values)
        invoice = _sum(values, [p.get("invoice_amount_field") for p in pairs]) + _extra_sum(extras, "invoice_amount")
        payment = _sum(values, [p.get("payment_amount_field") for p in pairs]) + _extra_sum(extras, "payment_amount")
    tail = 0.0 if status == "销项" else (contract or 0.0) - payment
    if is_blank(values.get("c_k")):
        tail_ratio = None
    elif (contract or 0.0) == 0:
        tail_ratio = 0.0
    else:
        tail_ratio = tail / (contract or 1.0)
    unpaid = 0.0 if status == "销项" else max(invoice - payment, 0.0)
    output = (budget or 0.0) if is_blank(values.get("c_k")) else (contract or 0.0) * (ratio or 0.0)

    # c_l = 项目承接年份，统一从项目编号第 5-8 位截取（不再从签订日期 c_g 派生）
    out["c_l"] = _year_digits(code, 5, 4)
    out["c_n"] = invoice
    out["c_o"] = payment
    out["c_p"] = tail
    out["c_q"] = tail_ratio
    out["c_r"] = unpaid
    out["c_u"] = output
    out["c_w"] = output * (to_number(values.get("c_v")) or 0.0)
    out["c_y"] = output * (to_number(values.get("c_x")) or 0.0)
    out["c_aa"] = output * (to_number(values.get("c_z")) or 0.0)
    out["c_ac"] = output * (to_number(values.get("c_ab")) or 0.0)
    # 打开项目资料：人工填写的优先（自动修正 UNC 根），留空则按规则自动组合
    folder = to_text(values.get("c_i"))
    if folder and settings:
        from .folder import fix_unc_root
        folder = fix_unc_root(folder, (settings.get("unc_root") or "").rstrip("\\/"))
    out["c_i"] = folder or folder_path_value(code, name, settings)
    # 兼容老路径：宽表年份列（新表路径下 pairs 已清空，此循环不执行）
    for p in pairs:
        if p.get("invoice_year_field"):
            out[p["invoice_year_field"]] = year_of(values.get(p.get("invoice_date_field")))
        if p.get("payment_year_field"):
            out[p["payment_year_field"]] = year_of(values.get(p.get("payment_date_field")))
    return out


def compute_fb(values: Dict[str, Any], pairs: List[Dict[str, Any]], settings: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    code = to_text(values.get("c_a")) or ""
    contract = to_number(values.get("c_i"))
    extras = ledger_extra_rows(values)
    invoice = _sum(values, [p.get("invoice_amount_field") for p in pairs]) + _extra_sum(extras, "invoice_amount")
    payment = _sum(values, [p.get("payment_amount_field") for p in pairs]) + _extra_sum(extras, "payment_amount")
    tail = (contract or 0.0) - payment
    ratio = 0.0 if (contract or 0.0) == 0 else tail / (contract or 1.0)
    out["c_j"] = invoice
    out["c_k"] = payment
    out["c_l"] = invoice - payment
    out["c_m"] = tail
    out["c_n"] = ratio
    out["c_p"] = to_number(values.get("c_h")) if is_blank(values.get("c_i")) else contract
    out["c_q"] = _year_digits(code, 1, 4)
    out["c_r"] = _year_digits(code, 1, 4) if to_text(values.get("c_t")) == "否" else None
    return out


def compute_multi(values: Dict[str, Any], pairs: List[Dict[str, Any]], settings: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    contract = to_number(values.get("c_h"))
    extras = ledger_extra_rows(values)
    invoice = _sum(values, [p.get("invoice_amount_field") for p in pairs]) + _extra_sum(extras, "invoice_amount")
    payment = _sum(values, [p.get("payment_amount_field") for p in pairs]) + _extra_sum(extras, "payment_amount")
    out["c_i"] = invoice
    out["c_j"] = payment
    out["c_k"] = invoice - payment
    out["c_l"] = (contract or 0.0) - payment
    out["c_m"] = None if (contract or 0.0) == 0 else ((contract or 0.0) - payment) / (contract or 1.0)
    return out


def compute_row(sheet: Dict[str, Any], values: Dict[str, Any], settings: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    key = sheet["key"]
    pairs = sheet.get("pairs") or []
    if key == "projects":
        return compute_projects(values, pairs, settings)
    if key == "fb":
        return compute_fb(values, pairs, settings)
    if key == "multi":
        return compute_multi(values, pairs, settings)
    return {}


def derived_fields(sheet: Dict[str, Any]) -> List[str]:
    if sheet["key"] == "projects":
        base = ["c_i", "c_l", "c_m", "c_n", "c_o", "c_p", "c_q", "c_r", "c_u", "c_w", "c_y", "c_aa", "c_ac"]
        for p in sheet.get("pairs", []):
            for k in ("invoice_year_field", "payment_year_field"):
                if p.get(k):
                    base.append(p[k])
        return base
    if sheet["key"] == "fb":
        return ["c_j", "c_k", "c_l", "c_m", "c_n", "c_p", "c_q", "c_r"]
    if sheet["key"] == "multi":
        return ["c_i", "c_j", "c_k", "c_l", "c_m"]
    return []
