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


def compute_projects(values: Dict[str, Any], pairs: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    code = to_text(values.get("c_a")) or ""
    name = to_text(values.get("c_d")) or ""
    contract = to_number(values.get("c_k"))
    budget = to_number(values.get("c_j"))
    ratio = to_number(values.get("c_t"))
    status = to_text(values.get("c_s"))
    invoice = _sum(values, [p.get("invoice_amount_field") for p in pairs])
    payment = _sum(values, [p.get("payment_amount_field") for p in pairs])
    tail = 0.0 if status == "销项" else (contract or 0.0) - payment
    if is_blank(values.get("c_k")):
        tail_ratio = None
    elif (contract or 0.0) == 0:
        tail_ratio = 0.0
    else:
        tail_ratio = tail / (contract or 1.0)
    unpaid = 0.0 if status == "销项" else max(invoice - payment, 0.0)
    output = (budget or 0.0) if is_blank(values.get("c_k")) else (contract or 0.0) * (ratio or 0.0)

    out["c_l"] = year_of(values.get("c_g"))
    out["c_m"] = _year_digits(code, 5, 4)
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
    rel = "\\" + str(_year_digits(code, 5, 4) or "") + "年项目资料\\" + (mid(code, 5, 8) or "") + "  " + name
    out["c_h"] = rel
    out["c_i"] = DEFAULT_UNC_ROOT + rel
    for p in pairs:
        if p.get("invoice_year_field"):
            out[p["invoice_year_field"]] = year_of(values.get(p.get("invoice_date_field")))
        if p.get("payment_year_field"):
            out[p["payment_year_field"]] = year_of(values.get(p.get("payment_date_field")))
    return out


def compute_fb(values: Dict[str, Any], pairs: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    code = to_text(values.get("c_a")) or ""
    contract = to_number(values.get("c_i"))
    invoice = _sum(values, [p.get("invoice_amount_field") for p in pairs])
    payment = _sum(values, [p.get("payment_amount_field") for p in pairs])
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


def compute_multi(values: Dict[str, Any], pairs: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    contract = to_number(values.get("c_h"))
    invoice = _sum(values, [p.get("invoice_amount_field") for p in pairs])
    payment = _sum(values, [p.get("payment_amount_field") for p in pairs])
    out["c_i"] = invoice
    out["c_j"] = payment
    out["c_k"] = invoice - payment
    out["c_l"] = (contract or 0.0) - payment
    out["c_m"] = None if (contract or 0.0) == 0 else ((contract or 0.0) - payment) / (contract or 1.0)
    return out


def compute_row(sheet: Dict[str, Any], values: Dict[str, Any]) -> Dict[str, Any]:
    key = sheet["key"]
    pairs = sheet.get("pairs") or []
    if key == "projects":
        return compute_projects(values, pairs)
    if key == "fb":
        return compute_fb(values, pairs)
    if key == "multi":
        return compute_multi(values, pairs)
    return {}


def derived_fields(sheet: Dict[str, Any]) -> List[str]:
    if sheet["key"] == "projects":
        base = ["c_h", "c_i", "c_l", "c_m", "c_n", "c_o", "c_p", "c_q", "c_r", "c_u", "c_w", "c_y", "c_aa", "c_ac"]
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
