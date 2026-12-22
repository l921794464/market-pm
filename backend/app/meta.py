import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string, get_column_letter

from .config import META_CACHE, SOURCE_TEMPLATE

SHEET_DEFS = [
    {
        "key": "projects",
        "excel_name": "项目统计总表",
        "table": "projects",
        "title": "项目统计总表",
        "editable": True,
        "key_header": "项目编号",
        "name_header": "项目名称",
        "folder": True,
        "folder_field": "c_i",
        "pair_regex": None,  # 已迁移到 project_ledger 明细表，不再解析宽列
        # 迁移后跳过的列字母范围（宽明细 AD-BU + 派生年份 CM-DH + 已废弃 B/C/H/M）
        "skip_letters": {"B","C","H","M",
                         "AD","AE","AF","AG","AH","AI","AJ","AK",
                         "AL","AM","AN","AO","AP","AQ","AR","AS",
                         "AT","AU","AV","AW","AX","AY","AZ","BA",
                         "BB","BC","BD","BE","BF","BG","BH","BI",
                         "BJ","BK","BL","BM","BN","BO","BP","BQ",
                         "BR","BS","BT","BU",
                         "CM","CN","CO","CP","CQ","CR","CS","CT",
                         "CU","CV","CW","CX","CY","CZ","DA","DB",
                         "DC","DD","DE","DF","DG","DH"},
    },
    {
        "key": "fb",
        "excel_name": "FB-技术服务统计",
        "table": "fb_services",
        "title": "FB-技术服务统计",
        "editable": True,
        "key_header": "合同编号",
        "name_header": "项目名称",
        "folder": False,
        "folder_field": None,
        "pair_regex": r"^(收票金额|收票时间|付款金额|付款时间|付款日期)(\d+)$",
    },
    {
        "key": "multi",
        "excel_name": "多子项合同统计表",
        "table": "multi_contracts",
        "title": "多子项合同统计表",
        "editable": True,
        "key_header": "新项目编号",
        "name_header": "工程名称",
        "folder": False,
        "folder_field": None,
        "pair_regex": r"^(开票金额|开票时间|回款金额|回款时间)(\d+)$",
    },
    {
        "key": "yearly",
        "excel_name": "历年统计！",
        "table": None,
        "title": "历年统计",
        "editable": False,
        "key_header": "年份",
        "name_header": "年份",
        "folder": False,
        "folder_field": None,
        "pair_regex": None,
    },
]

# 动态明细：超出模板固定列数的记录以 JSON 形式存放在该字段中
LEDGER_EXTRA_FIELD = "ledger_extra"
LEDGER_KINDS = [
    {"key": "invoice_amount", "pair_key": "invoice_amount_field", "type": "number"},
    {"key": "invoice_date", "pair_key": "invoice_date_field", "type": "date"},
    {"key": "payment_amount", "pair_key": "payment_amount_field", "type": "number"},
    {"key": "payment_date", "pair_key": "payment_date_field", "type": "date"},
]

# 缓存版本号：meta 结构变化时递增，强制重建缓存
META_VERSION = 5

# header 覆盖：把 Excel 模板里的老 header 改成新语义名（不动 xlsx 文件）
HEADER_OVERRIDES = {
    "projects": {
        "c_l": "承接年份",
    },
}

GROUP_RANGES = {
    "projects": [
        ("basic", "基本信息", "A", "G"),
        ("archive", "资料路径", "H", "I"),
        ("finance", "金额与年份", "J", "O"),
        ("output", "尾款与产值", "P", "AC"),
        ("classify", "分类信息", "BV", "CC"),
        ("other", "其他信息", "CD", "CL"),
    ],
    "fb": [
        ("basic", "基本信息", "A", "I"),
        ("totals", "汇总", "J", "N"),
        ("period", "年份与类型", "O", "T"),
        ("ledger", "收票付款明细", "U", "AZ"),
        ("org", "组织信息", "BA", "BF"),
    ],
    "multi": [
        ("basic", "基本信息", "A", "H"),
        ("totals", "汇总", "I", "M"),
        ("ledger", "开票回款明细", "N", "Y"),
        ("other", "备注", "Z", "AB"),
    ],
}

DEFAULT_VISIBLE = {
    "projects": ["c_a", "c_d", "c_e", "c_f", "c_g", "c_k", "c_l", "c_n", "c_o", "c_p", "c_q", "c_r", "c_s", "c_u", "c_w", "c_y", "c_aa", "c_ac", "c_bw", "c_bx", "c_by", "c_bz", "c_cb", "c_cc"],
    "fb": ["c_a", "c_c", "c_d", "c_e", "c_f", "c_g", "c_i", "c_j", "c_k", "c_l", "c_m", "c_n", "c_q", "c_r", "c_s", "c_t", "c_ba", "c_bb", "c_bc"],
    "multi": ["c_a", "c_b", "c_c", "c_d", "c_e", "c_f", "c_g", "c_h", "c_i", "c_j", "c_k", "c_l", "c_m", "c_n", "c_o", "c_p", "c_q", "c_r", "c_s", "c_t", "c_u", "c_v", "c_w", "c_x", "c_y"],
    "yearly": ["c_a", "c_b", "c_c", "c_d", "c_e", "c_f", "c_g", "c_h", "c_i", "c_j", "c_k", "c_l", "c_m", "c_n"],
}

METRICS = {
    "projects": [
        {"field": "c_k", "label": "合同额"},
        {"field": "c_u", "label": "市场部产值"},
        {"field": "c_n", "label": "总开票金额"},
        {"field": "c_o", "label": "项目总回款"},
        {"field": "c_p", "label": "总尾款金额"},
        {"field": "c_r", "label": "开票未回款"},
    ],
    "fb": [
        {"field": "c_i", "label": "合同额"},
        {"field": "c_j", "label": "总收票金额"},
        {"field": "c_k", "label": "总付款金额"},
        {"field": "c_m", "label": "尾款金额"},
    ],
    "multi": [
        {"field": "c_h", "label": "合同额"},
        {"field": "c_i", "label": "总开票金额"},
        {"field": "c_j", "label": "项目总回款"},
        {"field": "c_l", "label": "总尾款金额"},
    ],
    "yearly": [],
}

DIMENSIONS = {
    "projects": [
        {"field": "c_l", "label": "年份"},
        {"field": "c_f", "label": "合同状态"},
        {"field": "c_bz", "label": "执行部门"},
        {"field": "c_bw", "label": "所属行业"},
        {"field": "c_bx", "label": "项目类型"},
        {"field": "c_by", "label": "项目地点"},
        {"field": "c_e", "label": "发包单位"},
    ],
    "fb": [
        {"field": "c_q", "label": "年份"},
        {"field": "c_f", "label": "合同状态"},
        {"field": "c_ba", "label": "执行部门"},
        {"field": "c_d", "label": "发包单位"},
    ],
    "multi": [
        {"field": "c_a", "label": "新项目编号"},
        {"field": "c_f", "label": "合同是否签订"},
        {"field": "c_e", "label": "发包单位"},
    ],
    "yearly": [],
}

CHARTS = {
    "projects": [
        {"key": "status_pie", "title": "合同状态占比", "type": "pie", "dimension": "c_f", "metric": "count"},
        {"key": "dept_bar", "title": "执行部门合同额 Top10", "type": "bar", "dimension": "c_bz", "metric": "c_k", "top_n": 10},
        {"key": "industry_bar", "title": "所属行业产值", "type": "bar", "dimension": "c_bw", "metric": "c_u", "top_n": 10},
        {"key": "type_pie", "title": "项目类型占比", "type": "pie", "dimension": "c_bx", "metric": "c_k"},
        {"key": "employer_bar", "title": "发包单位合同额 Top10", "type": "bar", "dimension": "c_e", "metric": "c_k", "top_n": 10},
    ],
    "fb": [
        {"key": "status_pie", "title": "合同状态占比", "type": "pie", "dimension": "c_f", "metric": "c_i"},
        {"key": "dept_bar", "title": "执行部门付款 Top10", "type": "bar", "dimension": "c_ba", "metric": "c_k", "top_n": 10},
        {"key": "employer_bar", "title": "发包单位合同额 Top10", "type": "bar", "dimension": "c_d", "metric": "c_i", "top_n": 10},
    ],
    "multi": [
        {"key": "project_bar", "title": "主项目合同额 Top10", "type": "bar", "dimension": "c_a", "metric": "c_h", "top_n": 10},
        {"key": "status_pie", "title": "签订状态占比", "type": "pie", "dimension": "c_f", "metric": "c_h"},
        {"key": "employer_bar", "title": "发包单位合同额 Top10", "type": "bar", "dimension": "c_e", "metric": "c_h", "top_n": 10},
    ],
    "yearly": [],
}


def _group_for(key: str, letter: str) -> Dict[str, str]:
    idx = column_index_from_string(letter)
    for gkey, label, start, end in GROUP_RANGES.get(key, []):
        if column_index_from_string(start) <= idx <= column_index_from_string(end):
            return {"key": gkey, "label": label}
    return {"key": "other", "label": "其他"}


def _detect_type(header: str, fmt: str) -> str:
    if not header.startswith("是否") and (header in ("年", "年份") or "年份" in header):
        return "year"
    if "yy" in (fmt or "").lower():
        return "date"
    if "0.00" in (fmt or "") or "0%" in (fmt or ""):
        return "number"
    if any(k in header for k in ("金额", "额", "产值", "预算", "比例", "占比", "数量", "回款")):
        return "number"
    return "text"


def _build_sheet(wb, cfg: Dict[str, Any]) -> Dict[str, Any]:
    ws = wb[cfg["excel_name"]]
    max_col = ws.max_column
    max_row = ws.max_row
    headers = [ws.cell(row=1, column=c).value for c in range(1, max_col + 1)]
    skip_letters = set(cfg.get("skip_letters") or set())
    columns: List[Dict[str, Any]] = []
    formula_fields = set()
    for i, header in enumerate(headers, start=1):
        letter = get_column_letter(i)
        if letter in skip_letters:
            continue  # 已迁移到 project_ledger，跳过宽列
        field = f"c_{letter.lower()}"
        header_text = ("" if header is None else str(header)).strip()
        # 应用 header 语义覆盖（例如 c_l → 承接年份）
        overrides = HEADER_OVERRIDES.get(cfg["key"], {})
        if field in overrides:
            header_text = overrides[field]
        proto = ws.cell(row=2, column=i)
        fmt = proto.number_format or "General"
        formula_count = 0
        filled_count = 0
        formula_proto = None
        for r in range(2, min(max_row, 400) + 1):
            v = ws.cell(row=r, column=i).value
            if v is None or (isinstance(v, str) and not v.strip()):
                continue
            filled_count += 1
            if isinstance(v, str) and v.startswith("="):
                formula_count += 1
                if formula_proto is None:
                    formula_proto = v
        # 以多数原则判定公式列：个别单元格残留公式不应把整列判为只读
        has_formula = filled_count > 0 and formula_count * 2 >= filled_count
        ctype = _detect_type(header_text, fmt)
        group = _group_for(cfg["key"], letter)
        columns.append({
            "letter": letter,
            "field": field,
            "header": header_text or f"列{letter}",
            "type": ctype,
            "editable": cfg["editable"] and not has_formula,
            "formula": has_formula,
            "formula_proto": formula_proto,
            "group": group["key"],
            "group_label": group["label"],
            "width": float(ws.column_dimensions[letter].width or 12),
            "number_format": fmt,
        })
        if has_formula:
            formula_fields.add(field)

    key_field = None
    name_field = None
    for c in columns:
        if c["header"] == cfg["key_header"]:
            key_field = c["field"]
        if c["header"] == cfg["name_header"]:
            name_field = c["field"]

    folder_field = cfg.get("folder_field")
    if folder_field:
        for c in columns:
            if c["field"] == folder_field:
                # 打开项目资料：默认由系统自动组合，同时允许手工修改
                c["editable"] = True
                c["formula"] = False
                formula_fields.discard(folder_field)

    pairs = []
    if cfg.get("pair_regex"):
        pat = re.compile(cfg["pair_regex"])
        found: Dict[int, Dict[str, Any]] = {}
        for c in reversed(columns):
            m = pat.match(c["header"])
            if not m:
                continue
            kind, n = m.group(1), int(m.group(2))
            item = found.setdefault(n, {"n": n})
            if kind.startswith("开票") or kind.startswith("收票"):
                prefix = "invoice"
                suffix = "amount" if "金额" in kind else "date"
            else:
                prefix = "payment"
                suffix = "amount" if "金额" in kind else "date"
            item[f"{prefix}_{suffix}_field"] = c["field"]
            item[f"{prefix}_{suffix}_letter"] = c["letter"]
        # 年份派生列
        for c in columns:
            m = re.match(r"^(开票年份|回款年份)(\d+)$", c["header"])
            if not m:
                continue
            prefix = "invoice" if m.group(1) == "开票年份" else "payment"
            n = int(m.group(2))
            found.setdefault(n, {"n": n})[f"{prefix}_year_field"] = c["field"]
            found.setdefault(n, {"n": n})[f"{prefix}_year_letter"] = c["letter"]
        pairs = [found[k] for k in sorted(found)]

    ledger = None
    if pairs:
        header_by_field = {c["field"]: c["header"] for c in columns}
        kinds = []
        for kind in LEDGER_KINDS:
            f = next((p.get(kind["pair_key"]) for p in pairs if p.get(kind["pair_key"])), None)
            if not f:
                continue
            label = re.sub(r"\d+$", "", header_by_field.get(f, "")) or kind["key"]
            kinds.append({"key": kind["key"], "label": label, "type": kind["type"]})
        if kinds:
            ledger = {
                "extra_field": LEDGER_EXTRA_FIELD,
                "fixed_count": len(pairs),
                "kinds": kinds,
            }

    return {
        "key": cfg["key"],
        "title": cfg["title"],
        "excel_name": cfg["excel_name"],
        "table": cfg["table"],
        "editable": cfg["editable"],
        "key_field": key_field,
        "key_header": cfg["key_header"],
        "name_field": name_field,
        "folder": cfg["folder"],
        "folder_field": folder_field,
        "columns": columns,
        "pairs": pairs,
        "ledger": ledger,
        "formula_fields": sorted(formula_fields),
        "default_visible": DEFAULT_VISIBLE.get(cfg["key"], [c["field"] for c in columns]),
        "metrics": METRICS.get(cfg["key"], []),
        "dimensions": DIMENSIONS.get(cfg["key"], []),
        "charts": CHARTS.get(cfg["key"], []),
        "max_column": max_col,
        "source_max_row": max_row,
    }


def build_meta() -> Dict[str, Any]:
    wb = load_workbook(SOURCE_TEMPLATE, data_only=False)
    sheets = []
    for cfg in SHEET_DEFS:
        if cfg["key"] == "yearly":
            ws = wb[cfg["excel_name"]]
            columns = []
            for i in range(1, ws.max_column + 1):
                header = ws.cell(row=1, column=i).value
                letter = get_column_letter(i)
                columns.append({
                    "letter": letter,
                    "field": f"c_{letter.lower()}",
                    "header": ("" if header is None else str(header)).strip() or f"列{letter}",
                    "type": "number" if i > 1 else "year",
                    "editable": False,
                    "formula": True,
                    "group": "yearly",
                    "group_label": "年度汇总",
                    "width": float(ws.column_dimensions[letter].width or 12),
                    "number_format": ws.cell(row=2, column=i).number_format or "General",
                })
            sheets.append({
                "key": "yearly", "title": cfg["title"], "excel_name": cfg["excel_name"],
                "table": None, "editable": False, "key_field": "c_a", "key_header": "年份",
                "name_field": "c_a", "folder": False, "folder_field": None,
                "columns": columns, "pairs": [], "ledger": None,
                "formula_fields": [], "default_visible": DEFAULT_VISIBLE["yearly"],
                "metrics": [], "dimensions": [], "charts": [],
                "max_column": ws.max_column, "source_max_row": ws.max_row,
            })
        else:
            sheets.append(_build_sheet(wb, cfg))
    data = {
        "sheets": sheets,
        "by_key": {s["key"]: s for s in sheets},
        "unc_root_default": r"\\User-20200904ic\1、市场部共享\2、项目资料",
    }
    return data


def load_meta(force: bool = False) -> Dict[str, Any]:
    if not force and META_CACHE.exists() and META_CACHE.stat().st_mtime >= SOURCE_TEMPLATE.stat().st_mtime:
        try:
            data = json.loads(META_CACHE.read_text(encoding="utf-8"))
            if data.get("version") == META_VERSION:
                return data
        except Exception:
            pass
    data = build_meta()
    data["version"] = META_VERSION
    META_CACHE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


_META: Optional[Dict[str, Any]] = None


def get_meta(force: bool = False) -> Dict[str, Any]:
    global _META
    if _META is None or force:
        _META = load_meta(force=force)
    return _META


def get_sheet(key: str) -> Dict[str, Any]:
    meta = get_meta()
    sheet = meta["by_key"].get(key)
    if not sheet:
        raise KeyError(key)
    return sheet


def field_map(sheet: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {c["field"]: c for c in sheet["columns"]}
