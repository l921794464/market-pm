"""轻量 AI 数据检索助手（本地 LLM + 结构化查询计划）。

设计要点：
- 模型只负责「自然语言 → 结构化查询计划(JSON)」，绝不让模型生成 SQL 或直接给数字；
- 查询计划经白名单校验后，复用现有数据访问链路（apply_filters / business_tables）执行；
- 汇总结论由程序根据真实查询结果生成，杜绝幻觉与编造数据；
- Ollama 不可用时自动降级为规则解析，保证功能不中断。
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

import requests
from sqlalchemy import Float, cast, func, select

from .db import get_session
from .meta import get_sheet
from .models import business_tables, get_settings
from .meta import field_map
from .schemas import FilterIn
from .routers.records import apply_filters

SHEET_KEYS = ("projects", "fb", "multi")
# 宜搭虚拟表 key 前缀（动态生成，不再硬编码）

SHEET_TIME: Dict[str, Dict[str, Optional[str]]] = {
    "projects": {"year": "c_l", "date": "c_g"},
    "fb": {"year": "c_q", "date": "c_g"},
    "multi": {"year": None, "date": "c_g"},
}
# 宜搭虚拟表 → yida.COMPARE_SETS key 映射（动态生成）
YIDA_SHEET_MAP: Dict[str, str] = {}
try:
    from .yida import COMPARE_SETS as _YIDA_SETS
    for _cfg in _YIDA_SETS:
        YIDA_SHEET_MAP[f"yida_{_cfg['key']}"] = _cfg["key"]
except Exception:
    pass
OPS = {"eq", "ne", "contains", "in", "gte", "lte", "between", "empty", "not_empty"}
DEFAULT_MODEL = "deepseek-r1:8b"
MAX_ROWS = 50


# ---------------------------------------------------------------- 词表 / 目录
def catalog() -> Dict[str, Any]:
    """构建给模型看的精简数据字典，同时用于白名单校验。"""
    out: Dict[str, Any] = {}
    for key in ("projects", "fb", "multi"):
        sheet = get_sheet(key)
        dims = [{"field": d["field"], "label": d["label"]} for d in sheet.get("dimensions", [])]
        metrics = [{"field": m["field"], "label": m["label"]} for m in sheet.get("metrics", [])]
        out[key] = {
            "title": sheet.get("title") or key,
            "key_field": sheet.get("key_field"),
            "name_field": sheet.get("name_field"),
            "dimensions": dims,
            "metrics": metrics,
            "time": SHEET_TIME.get(key, {}),
        }
    # 宜搭虚拟表字典（动态从 COMPARE_SETS 生成，覆盖所有表单）
    from .yida import COMPARE_SETS
    for cfg in COMPARE_SETS:
        key = cfg["key"]
        form_name = cfg.get("form_name", key)
        mode = cfg.get("mode", "field")
        if mode == "aggregate":
            # 按项目汇总型（开票登记/回款登记）
            dims = [{"field": "project", "label": "所属项目"}]
            metrics = [{"field": "amount", "label": cfg.get("amount_label", "金额")}]
            out[f"yida_{key}"] = {
                "title": f"宜搭·{form_name}（每笔明细）",
                "key_field": "project", "name_field": "project",
                "dimensions": dims,
                "metrics": metrics,
                "time": {"year": None, "date": "created"},
            }
        else:
            # 字段映射型（承接项目登记/采购项目登记）
            fields = cfg.get("fields", [])
            dims = []
            metrics = []
            for f in fields:
                item = {"field": f["yida"], "label": f["label"]}
                if f.get("type") == "number":
                    metrics.append(item)
                else:
                    dims.append(item)
            out[f"yida_{key}"] = {
                "title": f"宜搭·{form_name}",
                "key_field": cfg.get("key_yida", ""),
                "name_field": cfg.get("name_yida", ""),
                "dimensions": dims,
                "metrics": metrics,
                "time": {"year": None, "date": "created"},
            }
    return out


def _sheet(key: str) -> Dict[str, Any]:
    return get_sheet(key)


def _metric_label(sheet: Dict[str, Any], field: str) -> str:
    if field == "count":
        return "记录数"
    for m in sheet.get("metrics", []):
        if m["field"] == field:
            return m["label"]
    for c in sheet.get("columns", []):
        if c["field"] == field:
            return c["header"]
    return field


# ---------------------------------------------------------------- Ollama
def ollama_config(settings: Dict[str, Any]) -> Tuple[str, str]:
    url = (settings.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")
    model = (settings.get("ollama_model") or DEFAULT_MODEL).strip()
    return url, model


MODEL_PREFERENCE = [
    "qwen2.5:1.5b",
    "qwen2.5:1.5b-instruct",
    "qwen2.5:3b",
    "qwen2.5:3b-instruct",
    "qwen2.5:7b-instruct",
    "deepseek-r1:8b",
]


def _pick_model(configured: str, models: List[str]) -> str:
    """优先使用配置的模型；未安装时按轻量优先顺序自动挑选，避免内存不足。"""
    names = [m for m in models if m]
    if configured and configured in names:
        return configured
    if configured:
        short = configured.split(":")[0]
        for name in names:
            if name.split(":")[0] == short:
                return name
    for candidate in MODEL_PREFERENCE:
        if candidate in names:
            return candidate
    return names[0] if names else ""


def ollama_status() -> Dict[str, Any]:
    db = _session()
    try:
        settings = get_settings(db)
    finally:
        db.close()
    url, model = ollama_config(settings)
    try:
        resp = requests.get(f"{url}/api/tags", timeout=5)
        data = resp.json()
        models = [m.get("name") for m in data.get("models", [])]
        resolved = _pick_model(model, models)
        return {
            "online": True, "url": url, "model": model, "models": models,
            "resolved_model": resolved, "model_ready": bool(resolved),
        }
    except Exception as exc:
        return {"online": False, "url": url, "model": model, "models": [],
                "resolved_model": "", "model_ready": False, "error": str(exc)}


def _session():
    from . import db as dbmod
    if dbmod.SessionLocal is None:
        raise RuntimeError("数据库未初始化")
    return dbmod.SessionLocal()


def _ask_model(question: str, today: str, feedback: Optional[str] = None,
               prev_plan: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    db = _session()
    try:
        settings = get_settings(db)
    finally:
        db.close()
    url, configured = ollama_config(settings)
    try:
        tags = requests.get(f"{url}/api/tags", timeout=5).json()
        installed = [m.get("name") for m in tags.get("models", [])]
    except Exception:
        return None
    if not installed:
        return None
    # 依次尝试：配置模型 → 轻量优先顺序 → 其余已装模型（内存不足的模型会失败并自动换下一个）
    primary = _pick_model(configured, installed)
    ordered: List[str] = []
    for name in [primary] + MODEL_PREFERENCE + sorted(installed):
        if name and name in installed and name not in ordered:
            ordered.append(name)
    if not ordered:
        return None
    cat = catalog()
    schema_hint = {
        key: {
            "title": v["title"],
            # 字段代码 → 中文含义；输出时必须使用左侧字段代码
            "metrics": {m["field"]: m["label"] for m in v["metrics"]},
            "dimensions": {d["field"]: d["label"] for d in v["dimensions"]},
            "has_year": bool(v["time"].get("year")),
            "has_date": bool(v["time"].get("date")),
        }
        for key, v in cat.items()
    }
    system = (
        "你是数据查询意图解析器。把用户问题转成 JSON 查询计划，只输出 JSON，不要解释。\n"
        f"今天是 {today}。\n"
        f"可用数据表：{json.dumps(schema_hint, ensure_ascii=False)}\n"
        "输出格式：\n"
        '{"sheet":"projects|fb|multi|yida_invoice|yida_payment|yida_purchase",'
        '"intent":"count|sum|group|list",'
        '"metrics":["c_xx"],"group_by":["c_xx"],'
        '"agg":"sum|avg|count|count_distinct|min|max",'
        '"time":{"year":null,"quarter":null,"month":null},'
        '"filters":[{"field":"c_xx","op":"eq|ne|contains|in|gte|lte|between","value":"值"}],'
        '"sort":{"field":"c_xx","order":"desc|asc"},'
        '"limit":10}\n'
        "输出示例："
        '{"sheet":"projects","intent":"sum","metrics":["c_k"],"group_by":[],"agg":"sum",'
        '"time":{"year":2026,"quarter":null,"month":null},'
        '"filters":[{"field":"c_e","op":"eq","value":"某单位"}],"limit":10}\n'
        "规则：\n"
        "1. metrics/group_by/filters[].field/sort.field 只能填上面的字段代码（c_ 开头），"
        "禁止填中文标签、禁止编造字段；中文只用于理解含义；\n"
        "2. 只问数量→intent=count，metrics 留空；问金额合计→intent=sum；"
        "问「按X分别/各X/哪个X最多」→intent=group 且 group_by 填维度；问「有哪些/列出」→intent=list；\n"
        "3. 时间只填 year/quarter/month 数字，不要自己算日期；\n"
        "4. 与数据表无关的问题，sheet 填 null。\n"
        "5. 用户说「今年」按当前年份，说「去年」减一年。\n"
        "6. 当用户提到「宜搭」「钉钉」或问每笔开票/回款明细时，使用 yida_invoice / yida_payment 表；"
        "提到「采购」时用 yida_purchase；本地汇总统计优先用 projects/fb/multi。\n"
        "7. 用户问「平均」→agg=avg（按记录数平均，空值按 0 计）；问「最大/最小」→agg=max/min；"
        "问「排名/前N」→填 sort 和 limit。\n"
        "8. 用户点名了单位/客户/项目名称时，必须生成对应筛选条件（发包单位用 c_e），不要丢掉。"
    )
    messages = [
        {"role": "system", "content": system},
    ]
    # 注入上一轮上下文（追问场景），让模型做增量修改而非重新理解
    if prev_plan:
        context_q = prev_plan.get("context_question", "")
        context_a = prev_plan.get("context_answer", "")
        # 如果有完整结构化计划（未来扩展），优先使用
        structured_plan = prev_plan.get("sheet")
        if structured_plan:
            prev_brief = {
                "sheet": prev_plan.get("sheet"),
                "intent": prev_plan.get("intent"),
                "metrics": prev_plan.get("metrics"),
                "group_by": prev_plan.get("group_by"),
                "time": prev_plan.get("time"),
                "filters": prev_plan.get("filters"),
                "agg": prev_plan.get("agg"),
            }
            messages.append({
                "role": "user",
                "content": f"上一轮查询计划：{json.dumps(prev_brief, ensure_ascii=False)}\n"
                           f"用户本轮追问：{question}\n"
                           f"要求：基于上一轮计划做增量修改（如改年份、改分组、加筛选），"
                           f"用户本轮未提及的指标、时间、筛选必须原样保留；"
                           f"如果是纠正（如“不是X，是Y”），替换错误字段并保留其他条件。"
                           f"字段一律使用字段代码。只输出 JSON。",
            })
        elif context_q:
            # 只有上一轮的问题和回答文本（当前模式）
            ctx_text = f"上一轮用户问：{context_q}\n上一轮回答：{context_a}\n" if context_a else f"上一轮用户问：{context_q}\n"
            messages.append({
                "role": "user",
                "content": ctx_text +
                           f"用户本轮追问：{question}\n"
                           f"要求：理解追问的指代关系（如'那按部门呢'指继承上一轮的年份和筛选，只改分组维度）。"
                           f"如果用户是在纠正上一轮（如'不是X，是Y'），替换错误字段、保留其他条件。"
                           f"字段名用代码（如 c_e），不要用中文标签。只输出 JSON。",
            })
    else:
        messages.append({"role": "user", "content": question})
    if feedback:
        messages.append({"role": "user", "content": f"上一次输出有问题：{feedback}\n请修正后重新只输出 JSON。"})
    payload = {
        "messages": messages,
        "stream": False,
        "format": "json",
        "think": False,
        "options": {"temperature": 0, "num_predict": 320, "num_ctx": 4096},
    }
    for model in ordered:
        payload["model"] = model
        try:
            resp = requests.post(f"{url}/api/chat", json=payload, timeout=1800)
            data = resp.json()
            content = (data.get("message") or {}).get("content") or ""
        except Exception:
            continue
        plan = _extract_json(content)
        if plan:
            plan["_model"] = model
            return plan
    return None


def _extract_json(text: str) -> Optional[Dict[str, Any]]:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        pass
    match = re.search(r"\{.*\}", text, re.S)
    if match:
        try:
            return json.loads(match.group(0))
        except Exception:
            return None
    return None


# ---------------------------------------------------------------- 实体解析器（确定性值→字段映射）
# 业务别名表：用户说法 → 字段代码
BUSINESS_FIELD_ALIASES = {
    "甲方": "c_e", "业主": "c_e", "发包单位": "c_e", "客户": "c_e", "承揽单位": "c_e",
    "地点": "c_by", "地区": "c_by", "所在地": "c_by", "项目地点": "c_by",
    "部门": "c_bz", "执行部门": "c_bz", "所属部门": "c_bz",
    "状态": "c_f", "项目状态": "c_f",
    "类别": "c_bx", "项目类别": "c_bx",
}


def _resolve_entities(question: str, sheet_key: str) -> List[Dict[str, Any]]:
    """扫描用户问题，在文本维度字段的去重值中查找精确匹配，
    返回确定性的筛选条件列表。这比让 7B 模型猜"滁州市琅琊区水利局"属于哪个字段可靠得多。

    同一个值可能同时出现在多个文本维度（例如单位名也可能被误填进项目地点），
    这里按「别名提示 > 发包单位 > 字段顺序」选择唯一字段，避免一个实体被注入多次。
    """
    sheet = _sheet(sheet_key)
    table = business_tables().get(sheet_key)
    if table is None:
        return []

    # 只查文本维度字段（排除数值、日期、年份字段，避免把“2026”当成实体）
    time_spec = SHEET_TIME.get(sheet_key) or {}
    exclude = {time_spec.get("year"), time_spec.get("date")}
    text_dims = [
        d["field"] for d in sheet.get("dimensions", [])
        if d.get("field") in table.c
        and d["field"] not in exclude
        and table.c[d["field"]].type.python_type == str
    ]
    if not text_dims:
        return []

    db = _session()
    try:
        from sqlalchemy import distinct
        matches: Dict[str, List[str]] = {}
        for field in text_dims:
            try:
                rows = db.execute(select(distinct(table.c[field]))).fetchall()
                values = [r[0] for r in rows if r[0] and str(r[0]).strip()]
            except Exception:
                continue
            # 在问题中精确匹配每个值（长值优先，避免短值抢先命中）
            # 阈值 >=3：覆盖"天津市/已签订/安徽省"等短值（>=4 会把它们全挡掉）
            for val in values:
                val_str = str(val).strip()
                if len(val_str) >= 3 and val_str in question:
                    matches.setdefault(val_str, []).append(field)

        if not matches:
            return []

        # 去吞并保护：若某值被另一个更长的命中值（更长实体）包含，则丢弃该短值。
        # 例：单位名"...勘测设计研究院"命中后，"勘测设计"(项目类型)不应再单独命中。
        hit_values = sorted(matches.keys(), key=len, reverse=True)
        swallowed: set = set()
        for i, v in enumerate(hit_values):
            for longer in hit_values[:i]:
                if v != longer and v in longer:
                    swallowed.add(v)
                    break
        hit_values = [v for v in hit_values if v not in swallowed]

        # 用户问题里显式提到的维度别名，优先级最高
        alias_fields = {
            field for alias, field in BUSINESS_FIELD_ALIASES.items()
            if alias in question
        }
        resolved: List[Dict[str, Any]] = []
        for val_str in hit_values:
            fields = matches[val_str]
            preferred = [f for f in fields if f in alias_fields]
            if preferred:
                field = preferred[0]
            elif "c_e" in fields:
                # 单位/客户名称默认落在发包单位，避免被“项目地点”截走
                field = "c_e"
            else:
                field = fields[0]
            resolved.append({"field": field, "op": "eq", "value": val_str})
        return resolved
    finally:
        db.close()


def _filter_key(f: Dict[str, Any]) -> Tuple[Any, Any, str]:
    return (
        f.get("field"),
        f.get("op"),
        json.dumps(f.get("value"), ensure_ascii=False, sort_keys=True, default=str),
    )


def _dedupe_filters(filters: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按 (字段, 操作, 值) 去重，避免同一条件在 SQL 和 chips 中重复出现。"""
    seen = set()
    out: List[Dict[str, Any]] = []
    for f in filters:
        if not isinstance(f, dict):
            continue
        key = _filter_key(f)
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
    return out


def _merge_entity_filters(plan: Dict[str, Any], entity_filters: List[Dict[str, Any]]) -> Dict[str, Any]:
    """把确定性实体解析结果写入计划，并替换模型猜错的同值字段。

    模型经常把“滁州市琅琊区水利局”当成项目地点(c_by)。如果实体解析确认它属于
    发包单位(c_e)，就必须删除 c_by 上的同值筛选，否则会得到 0 条或错误结果。
    """
    if not entity_filters:
        return plan
    value_to_field = {str(ef["value"]): ef["field"] for ef in entity_filters}
    filters: List[Dict[str, Any]] = []
    for f in plan.get("filters") or []:
        if not isinstance(f, dict):
            continue
        value = f.get("value")
        if isinstance(value, str) and value in value_to_field \
                and f.get("field") != value_to_field[value]:
            # 同一实体值出现在错误维度上 → 丢弃，交给实体解析器重新落到正确字段
            continue
        filters.append(f)

    filters = _dedupe_filters(filters)
    existing = {_filter_key(f) for f in filters}
    for ef in entity_filters:
        key = _filter_key(ef)
        if key not in existing:
            filters.append(dict(ef))
            existing.add(key)
    plan["filters"] = filters
    return plan


# ---------------------------------------------------------------- 计划校验
def _validate_plan(plan: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    if not isinstance(plan, dict):
        return None, "模型未返回有效结构"
    sheet_key = plan.get("sheet")

    # 宜搭虚拟表走单独校验路径（优先判断，避免被本地表白名单拦截）
    if sheet_key in YIDA_SHEET_MAP:
        return _validate_yida_plan(sheet_key, plan)

    # 本地表白名单校验
    if sheet_key not in SHEET_KEYS:
        return None, "该问题超出当前数据库覆盖范围"

    sheet = _sheet(sheet_key)
    table = business_tables()[sheet_key]
    metric_fields = {m["field"] for m in sheet.get("metrics", [])}
    dim_fields = {d["field"] for d in sheet.get("dimensions", [])}

    # 标签→字段代码双向映射（模型可能返回中文标签而非字段代码）
    label_to_field: Dict[str, str] = {}
    for m in sheet.get("metrics", []):
        label_to_field[m["label"]] = m["field"]
    for d in sheet.get("dimensions", []):
        label_to_field[d["label"]] = d["field"]
    # 项目名称/编号也作为合法分组维度（"X最多的项目"按名称分组排名）
    name_field = sheet.get("name_field")
    key_field = sheet.get("key_field")

    def _resolve_field(val: str) -> Optional[str]:
        """接受字段代码或中文标签，统一映射为字段代码。
        额外允许 name_field / key_field 作为分组维度（项目级排名场景）。"""
        if val in metric_fields or val in dim_fields:
            return val
        if val in label_to_field:
            return label_to_field[val]
        # 项目级排名：允许按项目名称/编号分组
        if val in (name_field, key_field) and val in table.c:
            return val
        if val in ("项目", "项目名称", "项目名", "名称") and name_field in table.c:
            return name_field
        return None

    intent = plan.get("intent") or "count"
    if intent not in ("count", "sum", "group", "list"):
        intent = "count"

    # 指标归一化：同时接受字段代码和中文标签
    raw_metrics = plan.get("metrics") or []
    metrics = []
    for m in raw_metrics[:4]:
        resolved = _resolve_field(m)
        if resolved and resolved in metric_fields and resolved in table.c:
            metrics.append(resolved)

    # 分组归一化（允许维度字段 + 项目名称/编号字段，支持项目级排名）
    groupable = dim_fields | {name_field, key_field} - {None}
    raw_group = plan.get("group_by") or []
    group_by = []
    for g in raw_group[:2]:
        resolved = _resolve_field(g)
        if resolved and resolved in groupable and resolved in table.c:
            group_by.append(resolved)
    # 非 group 意图不保留分组，避免 chips 显示“分组：项目地点”但实际执行的是标量统计
    if intent != "group":
        group_by = []

    filters: List[Dict[str, Any]] = []
    date_fields = {c["field"] for c in sheet.get("columns", []) if c.get("type") == "date"}
    valid_field_set = {c["field"] for c in sheet["columns"]}
    unknown_fields: List[str] = []
    for f in (plan.get("filters") or [])[:6]:
        if not isinstance(f, dict):
            continue
        raw_field, op, value = f.get("field"), f.get("op") or "eq", f.get("value")
        # P0-1: 归一化字段名（标签→字段代码）
        field = _resolve_field(raw_field)
        if not field or field not in table.c or field not in valid_field_set:
            # P0-2: 不再静默丢弃，记录未知字段供错误反馈
            unknown_fields.append(str(raw_field))
            continue
        # 日期条件统一由 time 块确定性换算，丢弃模型自行编造的日期区间
        if field in date_fields:
            continue
        if op not in OPS:
            continue
        filters.append({"field": field, "op": op, "value": value})

    # P0-2: 严格校验——只要有任意筛选字段无法识别就中止并让模型重试。
    # 过去只在“全部筛选都无效”时报错，导致部分条件被静默丢弃，
    # 一个精确问题会被悄悄扩大成全表统计（例如单位筛选丢失后返回 99 个项目）。
    if unknown_fields:
        available_dims = [f"{d['label']}({d['field']})" for d in sheet.get("dimensions", [])]
        available_metrics = [f"{m['label']}({m['field']})" for m in sheet.get("metrics", [])]
        return None, (
            f"筛选字段「{'、'.join(unknown_fields)}」无法识别。"
            f"可用维度：{'、'.join(available_dims)}；可用指标：{'、'.join(available_metrics)}。"
            f"请在 filters[].field 中只使用字段代码（如 c_e、c_l），不要填中文标签。"
        )

    time_part = plan.get("time") or {}
    year = time_part.get("year")
    quarter = time_part.get("quarter")
    month = time_part.get("month")
    time_filters, time_note = _time_filters(sheet_key, table, year, quarter, month, metrics)
    filters.extend(time_filters)
    filters = _dedupe_filters(filters)

    if intent == "group" and not group_by:
        return None, "未识别到分组维度"
    # P0 修复：sum/avg 但 metrics 为空时，不再静默降级为 count，
    # 而是返回错误让模型重试，并给出正确的字段代码示例
    if intent in ("sum",) and not metrics:
        available_metrics = [f"{m['label']}({m['field']})" for m in sheet.get("metrics", [])]
        return None, f"指标为空。可用指标：{'、'.join(available_metrics)}。请在 metrics 中填写字段代码（如 c_k），不要填中文标签。"
    # agg=avg/max/min 但 metrics 为空时，同样报错
    agg_val = plan.get("agg") or "sum"
    if agg_val in ("avg", "max", "min") and not metrics:
        available_metrics = [f"{m['label']}({m['field']})" for m in sheet.get("metrics", [])]
        return None, f"聚合函数 {agg_val} 需要指定数值指标。可用指标：{'、'.join(available_metrics)}。"

    try:
        limit = int(plan.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    limit = max(1, min(limit, MAX_ROWS))

    # DSL v2: 排序支持（也做标签→代码归一化）
    sort_part = plan.get("sort") or {}
    sort_raw = sort_part.get("field") if isinstance(sort_part, dict) else None
    sort_field = _resolve_field(sort_raw) if sort_raw else None
    sort_order = sort_part.get("order", "desc") if isinstance(sort_part, dict) else "desc"
    if sort_field and sort_field not in metric_fields and sort_field not in dim_fields:
        sort_field = None
    if sort_order not in ("asc", "desc"):
        sort_order = "desc"

    # DSL v2: 聚合函数支持（默认 sum）
    agg = plan.get("agg") or "sum"
    if agg not in ("sum", "avg", "count", "count_distinct", "min", "max"):
        agg = "sum"

    return {
        "sheet": sheet_key,
        "intent": intent,
        "metrics": metrics,
        "group_by": group_by,
        "filters": filters,
        "limit": limit,
        "time": {"year": year, "quarter": quarter, "month": month},
        "time_note": time_note,
        "sort_field": sort_field,
        "sort_order": sort_order,
        "agg": agg,
    }, None


def _validate_yida_plan(sheet_key: str, plan: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """校验宜搭虚拟表查询计划（不依赖 business_tables）。"""
    catalog_entry = catalog()[sheet_key]
    metric_fields = {m["field"] for m in catalog_entry["metrics"]}
    dim_fields = {d["field"] for d in catalog_entry["dimensions"]}

    intent = plan.get("intent") or "count"
    if intent not in ("count", "sum", "group", "list"):
        intent = "count"

    metrics = [m for m in (plan.get("metrics") or []) if m in metric_fields][:2]
    group_by = [g for g in (plan.get("group_by") or []) if g in dim_fields][:1]

    # 文本筛选（如 project contains "XX项目"）
    filters: List[Dict[str, Any]] = []
    for f in (plan.get("filters") or [])[:3]:
        if not isinstance(f, dict):
            continue
        field, op, value = f.get("field"), f.get("op") or "eq", f.get("value")
        if field not in dim_fields and field not in metric_fields:
            continue
        if op not in OPS:
            continue
        filters.append({"field": field, "op": op, "value": value})

    # 时间过滤（宜搭按 created 字符串过滤）
    time_part = plan.get("time") or {}
    year = time_part.get("year")
    quarter = time_part.get("quarter")
    month = time_part.get("month")

    if intent == "group" and not group_by:
        intent = "count"
    if intent == "sum" and not metrics:
        metrics = ["amount"]

    try:
        limit = int(plan.get("limit") or 10)
    except (TypeError, ValueError):
        limit = 10
    limit = max(1, min(limit, MAX_ROWS))

    return {
        "sheet": sheet_key,
        "intent": intent,
        "metrics": metrics,
        "group_by": group_by,
        "filters": filters,
        "limit": limit,
        "time": {"year": year, "quarter": quarter, "month": month},
        "time_note": None,
    }, None


def _execute_yida(sheet_key: str, plan: Dict[str, Any]) -> Dict[str, Any]:
    """执行宜搭查询：直连钉钉接口拉数据，在内存中聚合。"""
    from . import yida as yida_mod
    from .models import get_settings
    from . import db as dbmod

    session = dbmod.SessionLocal()
    try:
        settings = get_settings(session)
    finally:
        session.close()
    creds = yida_mod.credentials(settings)
    if not yida_mod.is_configured(creds):
        raise RuntimeError("宜搭凭据未配置")

    set_key = YIDA_SHEET_MAP[sheet_key]
    cfg = yida_mod.SET_BY_KEY[set_key]

    # 拉取宜搭实例
    raw_instances, meta = yida_mod.list_instances(creds, cfg["form_uuid"], max_instances=2000)
    instances = [yida_mod.parse_instance(item) for item in raw_instances]

    # 提取每条实例的标准化数据
    records: List[Dict[str, Any]] = []
    for inst in instances:
        values = inst["values"]
        rec: Dict[str, Any] = {
            "instance_id": inst["instance_id"],
            "created": inst["created"][:10] if inst["created"] else "",  # 转为 YYYY-MM-DD
            "creator": inst["creator"],
            "title": inst["title"],
        }
        if sheet_key == "yida_purchase":
            rec["project"] = str(values.get(cfg["name_yida"]) or "")
            rec["contract"] = yida_mod.to_number(values.get(cfg["fields"][1]["yida"])) or 0
            rec["received"] = yida_mod.to_number(values.get(cfg["fields"][2]["yida"])) or 0
            rec["paid"] = yida_mod.to_number(values.get(cfg["fields"][3]["yida"])) or 0
        else:
            # invoice / payment 都是按项目分组的明细
            rec["project"] = str(values.get(cfg["group_yida"]) or "")
            rec["amount"] = yida_mod.to_number(values.get(cfg["amount_yida"])) or 0
        records.append(rec)

    # 时间过滤
    time_f = plan.get("time") or {}
    year = time_f.get("year")
    quarter = time_f.get("quarter")
    month = time_f.get("month")
    if year:
        prefix = f"{year:04d}"
        records = [r for r in records if r["created"].startswith(prefix)]
    if year and month:
        prefix = f"{year:04d}-{month:02d}"
        records = [r for r in records if r["created"].startswith(prefix)]
    if year and quarter:
        start_month = 3 * quarter - 2
        end_month = 3 * quarter
        records = [r for r in records
                   if r["created"].startswith(f"{year:04d}-")
                   and start_month <= int(r["created"][5:7] or 0) <= end_month]

    # 文本筛选（project contains）
    for f in plan.get("filters") or []:
        if f["op"] == "contains" and f["field"] == "project":
            kw = str(f["value"]).lower()
            records = [r for r in records if kw in r["project"].lower()]

    total_fetched = len(records)

    # 按 intent 聚合
    if plan["intent"] == "group":
        group_field = plan["group_by"][0]  # 总是 "project"
        groups: Dict[str, Dict[str, Any]] = {}
        for r in records:
            key = r[group_field] or "未填"
            if key not in groups:
                groups[key] = {"project": key, "count": 0}
                if "amount" in plan["metrics"] or sheet_key in ("yida_invoice", "yida_payment"):
                    groups[key]["amount"] = 0
                for m in ("contract", "received", "paid"):
                    if m in plan["metrics"]:
                        groups[key][m] = 0
            groups[key]["count"] += 1
            for m in ("amount", "contract", "received", "paid"):
                if m in groups:
                    groups[key][m] += r.get(m, 0)
        rows = sorted(groups.values(),
                      key=lambda x: x.get(plan["metrics"][0] or "count", 0),
                      reverse=True)[: plan["limit"]]
        columns = [{"title": "项目", "dataIndex": "project"}]
        columns.append({"title": "笔数", "dataIndex": "count"})
        for m in plan["metrics"]:
            labels = {"amount": "金额", "contract": "合同额", "received": "收票", "paid": "付款"}
            columns.append({"title": labels.get(m, m), "dataIndex": m})
        chart = {
            "categories": [str(r.get("project") or "未填")[:20] for r in rows],
            "values": [float(r.get(plan["metrics"][0] or "count") or 0) for r in rows],
            "label": plan["metrics"][0] or "笔数",
        }
        return {"rows": rows, "columns": columns, "chart": chart,
                "total_fetched": total_fetched}

    if plan["intent"] == "list":
        cols = ["project", "amount", "created", "creator"] if sheet_key != "yida_purchase" \
            else ["project", "contract", "received", "paid", "created"]
        rows = [{k: r.get(k) for k in cols} for r in records[: plan["limit"]]]
        columns_map = {"project": "项目", "amount": "金额", "created": "创建日期",
                       "creator": "创建人", "contract": "合同额", "received": "收票", "paid": "付款"}
        columns = [{"title": columns_map[c], "dataIndex": c} for c in cols]
        return {"rows": rows, "columns": columns, "chart": None,
                "total_fetched": total_fetched}

    # count / sum
    count = len(records)
    row: Dict[str, Any] = {"count": count}
    for m in ("amount", "contract", "received", "paid"):
        if m in plan["metrics"]:
            row[m] = round(sum(r.get(m, 0) for r in records), 2)
    columns = [{"title": "笔数", "dataIndex": "count"}]
    labels = {"amount": "金额", "contract": "合同额", "received": "收票", "paid": "付款"}
    for m in plan["metrics"]:
        columns.append({"title": labels.get(m, m), "dataIndex": m})
    return {"rows": [row], "columns": columns, "chart": None,
            "total_fetched": total_fetched}


# 指标 → 时间口径映射（业务规则：按统计的指标决定用哪个时间字段）
# 合同额(c_k) 按签订时间(c_g)；开票额(c_n)/回款额(c_o) 按 ledger 明细表发生时间；
# 承接年份(c_l) 仅作项目立项年份，金额汇总时禁止用于筛选。
METRIC_TIME_FIELD: Dict[str, str] = {
    "c_k": "c_g",   # 合同额 → 签订日期
    "c_u": "c_g",   # 产值 → 随同合同口径，按签订日期
}
# 需要走 project_ledger 明细表的指标（type=invoice/payment）
LEDGER_METRICS: Dict[str, str] = {
    "c_n": "invoice",   # 开票额 → ledger type=invoice
    "c_o": "payment",  # 回款额 → ledger type=payment
}


def _pick_time_field(metrics: List[str], spec: Dict[str, Optional[str]]) -> Tuple[Optional[str], str]:
    """根据统计的指标，返回 (用于时间筛选的日期字段, 口径说明)。

    规则：
    - 若指标含开票额(c_n)或回款额(c_o) → 这些金额按 ledger 发生时间，
      但 projects 表无独立开票/回款日期列，因此返回 ledger 标识，由调用方特判。
    - 否则若指标含合同额/产值(c_k/c_u) → 用签订日期 c_g。
    - 都不匹配 → 回退承接年份 c_l（仅用于"数量计数"等不涉及金额的场景）。
    """
    if not metrics:
        return spec.get("year"), "承接年份"
    # 取第一个金额指标的口径
    first_metric = metrics[0]
    if first_metric in LEDGER_METRICS:
        return None, "ledger"
    if first_metric in METRIC_TIME_FIELD:
        return METRIC_TIME_FIELD[first_metric], "签订日期"
    return spec.get("year"), "承接年份"


def _time_filters(sheet_key: str, table, year, quarter, month,
                  metrics: Optional[List[str]] = None) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    spec = SHEET_TIME.get(sheet_key) or {}
    year_field, date_field = spec.get("year"), spec.get("date")
    filters: List[Dict[str, Any]] = []
    note = None
    if not year:
        return filters, note
    try:
        year = int(year)
    except (TypeError, ValueError):
        return filters, note

    # 按指标选择时间口径（核心业务规则）
    metrics = metrics or []
    time_field, calibre = _pick_time_field(metrics, spec)

    # 开票/回款金额 → 走 ledger 发生年份（在 projects 表上无法直接按发生时间筛选，
    # 因此用 c_l 承接年份近似会导致口径错误；这里改为直接查 ledger 表，由调用方特判）
    if calibre == "ledger":
        # projects 表无开票/回款独立日期列，时间条件无法落到 projects 行级。
        # 标记为 ledger 口径，调用方应转走 project_ledger 明细表。
        return filters, "ledger"

    # 合同额/产值 → 按签订日期 c_g 筛选（有季度/月份时按日期范围，否则按年份近似）
    use_date = time_field if time_field in table.c else None
    if quarter and use_date:
        import calendar
        q = max(1, min(int(quarter), 4))
        start = date(year, 3 * q - 2, 1)
        end_month = 3 * q
        _, end_day = calendar.monthrange(year, end_month)
        filters.append({"field": use_date, "op": "between",
                        "value": [start.isoformat(), date(year, end_month, end_day).isoformat()]})
        return filters, f"签订日期 {q} 季度"
    if month and use_date:
        import calendar
        m = max(1, min(int(month), 12))
        _, last_day = calendar.monthrange(year, m)
        filters.append({"field": use_date, "op": "between",
                        "value": [date(year, m, 1).isoformat(), date(year, m, last_day).isoformat()]})
        return filters, f"签订日期 {m} 月"
    # 只有年份：用签订日期做整年范围（而非承接年份 c_l）
    if use_date:
        filters.append({"field": use_date, "op": "between",
                        "value": [f"{year}-01-01", f"{year}-12-31"]})
        return filters, f"签订日期 {year} 年"
    # 兜底（无金额指标，纯计数）→ 承接年份
    if year_field and year_field in table.c:
        filters.append({"field": year_field, "op": "eq", "value": year})
        return filters, "承接年份"
    note = "该表没有年份字段，已忽略时间条件"
    return filters, note


# ---------------------------------------------------------------- 规则降级解析
RULE_SHEETS = [
    ("fb", ("采购", "收票", "付款", "分包", "技术服务", "fb")),
    ("multi", ("子项", "子合同", "多子项", "子项目")),
    ("projects", ("项目", "合同额", "开票", "回款", "产值", "尾款")),
]
RULE_METRICS = [
    (("合同额", "合同金额", "合同"), "c_k"),
    (("开票", "发票"), "c_n"),
    (("回款", "收款", "到账"), "c_o"),
    (("尾款", "欠款"), "c_p"),
    (("产值",), "c_u"),
]
RULE_DIMS = [
    (("部门",), "c_bz"),
    (("类型",), "c_bx"),
    (("状态",), "c_f"),
    (("行业",), "c_bw"),
    (("地点", "地区"), "c_by"),
    (("单位", "甲方", "客户"), "c_e"),
]


def _rule_plan(question: str, today: date) -> Optional[Dict[str, Any]]:
    text = question.strip()
    if not text:
        return None
    # 业务相关性闸门：必须命中业务词，避免把「写诗/天气」这类问题答成一条统计
    business_hit = any(
        w in text
        for _, words in RULE_SHEETS for w in words
    ) or any(w in text for _, words in RULE_METRICS for w in words) \
        or any(w in text for _, words in RULE_DIMS for w in words) \
        or any(w in text for w in ("项目", "合同", "金额", "统计", "合计", "汇总", "排名", "多少", "几个"))
    if not business_hit:
        return None
    sheet = "projects"
    explicit_sheet = False
    for key, words in RULE_SHEETS:
        if any(w in text.lower() for w in words):
            sheet = key
            explicit_sheet = key != "projects"
            break
    plan_sheet = _sheet(sheet)
    metrics_map = {m["label"]: m["field"] for m in plan_sheet.get("metrics", [])}
    metrics: List[str] = []
    for words, default_field in RULE_METRICS:
        if any(w in text for w in words):
            for label, field in metrics_map.items():
                if any(w in label for w in words):
                    metrics.append(field)
                    break
            else:
                if sheet == "projects":
                    metrics.append(default_field)
    # “多少个/几个/项目数”是在问数量，即使句子里出现“合同”也不应汇总金额
    count_ask = any(w in text for w in ("多少个", "几个", "项目数", "条数", "笔数", "数量"))
    if count_ask and not any(w in text for w in ("金额", "合同额", "总额", "合计", "总计")):
        metrics = []

    dims_map = {d["label"]: d["field"] for d in plan_sheet.get("dimensions", [])}
    group_by: List[str] = []
    for words, default_field in RULE_DIMS:
        if any(w in text for w in words):
            for label, field in dims_map.items():
                if any(w in label for w in words):
                    group_by.append(field)
                    break
            else:
                group_by.append(default_field)

    year = None
    m = re.search(r"(20\d{2})\s*年", text)
    if m:
        year = int(m.group(1))
    elif "去年" in text:
        year = today.year - 1
    elif "今年" in text or "本年" in text:
        year = today.year

    if "有哪些" in text or "列出" in text or "明细" in text:
        intent = "list"
    elif group_by or "按" in text or "分别" in text or "各" in text:
        intent = "group"
    elif metrics:
        intent = "sum"
    else:
        intent = "count"

    # 聚合函数识别：规则路径也要支持平均/最大/最小，否则“平均合同额”会被当成合计
    if "平均" in text or "均值" in text:
        agg = "avg"
    elif "最大" in text or "最高" in text:
        agg = "max"
    elif "最小" in text or "最低" in text:
        agg = "min"
    elif metrics:
        agg = "sum"
    else:
        agg = "count"

    quarter = None
    qm = re.search(r"第?([一二三四1-4])\s*季度", text)
    if qm:
        quarter = {"一": 1, "二": 2, "三": 3, "四": 4}.get(qm.group(1)) or int(qm.group(1))

    return {
        "sheet": sheet, "intent": intent, "metrics": metrics[:2],
        "group_by": group_by[:1], "time": {"year": year, "quarter": quarter, "month": None},
        "filters": [], "limit": 10, "agg": agg,
        "_explicit_sheet": explicit_sheet,
    }


# 出现这些词说明需要分组/对比/分析，规则无法独立完成，必须交给模型
_FAST_RULE_DENY = (
    "按", "各", "分别", "排名", "对比", "比较", "相比", "占比", "比例",
    "趋势", "变化", "增长", "为什么", "怎么", "如何", "明细", "列出",
    "哪些", "每月", "逐月", "每个", "情况", "分析", "预测", "拆开",
    "月度", "上半年", "下半年", "半年", "分布", "构成", "结构",
)


def _rule_fast_plan(question: str, today: date,
                    is_followup: bool = False) -> Optional[Dict[str, Any]]:
    """规则+实体解析足以确定的简单统计问题，直接生成计划，跳过本地大模型。

    CPU 环境下 7B 模型单次解析可能耗时数分钟，超时后还会降级；
    而“今年承揽某单位多少个项目”“今年项目平均合同额”这类问题
    规则和实体解析已经完全确定，没有必要等待模型。

    只接管“有明确年份的标量统计”；分组、排名、对比、明细、追问一律返回 None，
    继续交给模型处理。
    """
    text = question.strip()
    if not text or is_followup:
        return None
    if any(w in text for w in _FAST_RULE_DENY):
        return None
    # “前N名/TopN”需要排序，规则无法独立完成
    if re.search(r"前\s*\d+|top\s*\d+", text, flags=re.IGNORECASE):
        return None
    # 同一句出现多个年份（如“去年和今年对比”）需要模型理解
    if len(set(re.findall(r"(20\d{2})\s*年", text))) > 1:
        return None

    plan = _rule_plan(text, today)
    if not plan or plan.get("sheet") not in SHEET_KEYS:
        return None
    if plan.get("intent") not in ("count", "sum") or plan.get("group_by"):
        return None
    if plan["intent"] == "sum" and not plan.get("metrics"):
        return None

    entities: List[Dict[str, Any]] = []
    try:
        entities = _resolve_entities(text, plan["sheet"])
    except Exception:
        entities = []
    if entities:
        _merge_entity_filters(plan, entities)

    has_time = bool((plan.get("time") or {}).get("year"))
    # 既无时间限定又无实体 → 全表统计歧义较大，交给模型/兜底
    if not has_time and not entities:
        return None

    validated, _err = _validate_plan(plan)
    if not validated:
        return None
    return _drop_pinned_groups(validated)


# ---------------------------------------------------------------- 执行
def _build_agg_expr(column, agg: str):
    """根据聚合类型构建 SQLAlchemy 表达式。

    avg 使用「按记录数平均」口径：空值按 0 计入分母。
    例如“项目平均合同额”= 合同额合计 / 项目数，而不是只对有合同额的项目求平均。
    """
    if agg == "avg":
        return func.avg(func.coalesce(cast(column, Float), 0.0))
    if agg == "count":
        return func.count(column)
    if agg == "count_distinct":
        return func.count(func.distinct(column))
    if agg == "min":
        return func.min(cast(column, Float))
    if agg == "max":
        return func.max(cast(column, Float))
    return func.sum(cast(column, Float))  # 默认 sum


def _execute_ledger(db, plan: Dict[str, Any], metrics: List[str]) -> Optional[Dict[str, Any]]:
    """开票额(c_n)/回款额(c_o) 按 ledger 明细表的发生时间(occurred_at)筛选。

    业务规则：汇总开票金额按开票时间、汇总回款金额按回款时间（occurred_at），
    不使用承接年份(c_l)筛选。仅当指标全部属于 LEDGER_METRICS 且有时间条件时启用。
    """
    import calendar
    from sqlalchemy import text as sa_text

    # 只支持纯 ledger 指标（c_n 或 c_o），且二者不能混在一次查询里（type 不同）
    if not all(m in LEDGER_METRICS for m in metrics):
        return None
    ledger_types = {LEDGER_METRICS[m] for m in metrics}
    if len(ledger_types) > 1:
        return None  # 开票与回款混在一起 → 不特判，交给主流程近似

    ltype = ledger_types.pop()
    time_part = plan.get("time") or {}
    year = time_part.get("year")
    quarter = time_part.get("quarter")
    month = time_part.get("month")
    if not year:
        return None  # 无时间条件，无需 ledger 特判

    # 构造 occurred_at 时间范围
    year = int(year)
    if quarter:
        q = max(1, min(int(quarter), 4))
        start = date(year, 3 * q - 2, 1)
        _, end_day = calendar.monthrange(year, 3 * q)
        end = date(year, 3 * q, end_day)
    elif month:
        m = max(1, min(int(month), 12))
        _, last_day = calendar.monthrange(year, m)
        start = date(year, m, 1)
        end = date(year, m, last_day)
    else:
        start = date(year, 1, 1)
        end = date(year, 12, 31)

    # 从 plan.filters 提取 projects 表实体筛选（单位/地点/状态等），
    # 通过 project_id 关联回 projects 行级过滤
    entity_conditions = []
    params: Dict[str, Any] = {"ltype": ltype, "start": start.isoformat(), "end": end.isoformat()}
    for f in plan.get("filters") or []:
        field, op, value = f.get("field"), f.get("op"), f.get("value")
        if field in ("c_e", "c_by", "c_f", "c_bz", "c_bx", "c_bw") and op == "eq":
            entity_conditions.append(f"p.{field} = :v_{field}")
            params[f"v_{field}"] = value

    where_extra = ""
    if entity_conditions:
        where_extra = " AND " + " AND ".join(entity_conditions)

    # 统计符合条件的 ledger 总额
    sql = f"""
        SELECT COALESCE(SUM(l.amount), 0) AS amount, COUNT(*) AS cnt
        FROM project_ledger l
        JOIN projects p ON p.id = l.project_id
        WHERE l.type = :ltype
          AND l.occurred_at BETWEEN :start AND :end
          AND l.sheet_key = 'projects'
          {where_extra}
    """
    row = db.execute(sa_text(sql), params).mappings().first()
    if row is None:
        return None
    amount = float(row["amount"] or 0)
    cnt = int(row["cnt"] or 0)

    # 构造与主流程一致的返回结构
    label_map = {"c_n": "总开票金额", "c_o": "项目总回款"}
    data = {m: (amount if LEDGER_METRICS[m] == ltype else 0.0) for m in metrics}
    data["count"] = float(cnt)
    columns = [{"title": "记录数", "dataIndex": "count"}]
    for m in metrics:
        columns.append({"title": f"{label_map.get(m, m)}（合计）", "dataIndex": m})
    return {"rows": [data], "columns": columns, "chart": None}


def _execute(db, sheet_key: str, plan: Dict[str, Any]) -> Dict[str, Any]:
    # 宜搭虚拟表直连拉数据
    if sheet_key in YIDA_SHEET_MAP:
        return _execute_yida(sheet_key, plan)

    # 业务口径特判：开票额/回款额 按 ledger 明细表的发生时间(occurred_at)筛选，
    # 不使用承接年份(c_l)。仅标量 sum 分支启用（group/list 暂不特判）。
    if sheet_key == "projects" and plan.get("intent") in ("sum", "avg"):
        ledger_result = _execute_ledger(db, plan, plan.get("metrics") or [])
        if ledger_result is not None:
            return ledger_result

    sheet = _sheet(sheet_key)
    table = business_tables()[sheet_key]
    filters = [FilterIn(key=f["field"], op=f["op"], value=f["value"]) for f in plan["filters"]]
    agg = plan.get("agg", "sum")

    if plan["intent"] == "group":
        groups = plan["group_by"]
        exprs = [table.c[g].label(g) for g in groups] + [func.count().label("count")]
        for m in plan["metrics"]:
            exprs.append(_build_agg_expr(table.c[m], agg).label(m))
        stmt = select(*exprs).group_by(*[table.c[g] for g in groups])
        stmt = apply_filters(stmt, table, sheet, filters)
        rows = [dict(r) for r in db.execute(stmt).mappings()]
        # DSL v2: 使用排序字段，否则默认按第一个指标降序
        sort_key = plan.get("sort_field") or (plan["metrics"][0] if plan["metrics"] else "count")
        sort_reverse = plan.get("sort_order", "desc") == "desc"
        rows.sort(key=lambda r: r.get(sort_key) or 0, reverse=sort_reverse)
        rows = rows[: plan["limit"]]
        columns = [{"title": _dim_label(sheet, g), "dataIndex": g} for g in groups]
        columns.append({"title": "记录数", "dataIndex": "count"})
        for m in plan["metrics"]:
            columns.append({"title": _metric_label(sheet, m), "dataIndex": m})
        chart = {
            "categories": [str(r.get(groups[0]) or "未填") for r in rows],
            "values": [float(r.get(sort_key) or 0) for r in rows],
            "label": _metric_label(sheet, sort_key) if sort_key != "count" else "记录数",
        }
        return {"rows": rows, "columns": columns, "chart": chart}

    if plan["intent"] == "list":
        fields = [sheet["key_field"], sheet["name_field"]] + plan["metrics"]
        fields = [f for f in dict.fromkeys(fields) if f and f in table.c]
        stmt = select(*[table.c[f].label(f) for f in fields])
        stmt = apply_filters(stmt, table, sheet, filters)
        stmt = stmt.limit(plan["limit"])
        rows = [dict(r) for r in db.execute(stmt).mappings()]
        columns = [{"title": _metric_label(sheet, f), "dataIndex": f} for f in fields]
        return {"rows": rows, "columns": columns, "chart": None}

    exprs = [func.count().label("count")]
    for m in plan["metrics"]:
        # P0 修复：标量分支也使用 agg，不再写死 sum
        exprs.append(_build_agg_expr(table.c[m], agg).label(m))
    stmt = select(*exprs).select_from(table)
    stmt = apply_filters(stmt, table, sheet, filters)
    row = db.execute(stmt).mappings().first()
    data = {k: float(v or 0) for k, v in dict(row).items()} if row else {"count": 0}
    columns = [{"title": "记录数", "dataIndex": "count"}]
    agg_label = {"sum": "合计", "avg": "平均", "count": "计数", "count_distinct": "去重计数", "min": "最小", "max": "最大"}.get(agg, "合计")
    for m in plan["metrics"]:
        columns.append({"title": f"{_metric_label(sheet, m)}（{agg_label}）", "dataIndex": m})
    return {"rows": [data], "columns": columns, "chart": None}


def _dim_label(sheet: Dict[str, Any], field: str) -> str:
    for d in sheet.get("dimensions", []):
        if d["field"] == field:
            return d["label"]
    return field


def _cond_text(sheet: Dict[str, Any], plan: Dict[str, Any]) -> str:
    parts: List[str] = []
    for f in plan.get("filters") or []:
        label = _metric_label(sheet, f["field"])
        if f["op"] == "eq":
            parts.append(f"{label} = {f['value']}")
        elif f["op"] == "between":
            parts.append(f"{label} 介于 {f['value'][0]} ~ {f['value'][1]}")
        elif f["op"] in ("gte", "lte"):
            parts.append(f"{label} {'≥' if f['op'] == 'gte' else '≤'} {f['value']}")
        elif f["op"] == "in":
            parts.append(f"{label} 属于 {f['value']}")
        else:
            parts.append(f"{label} {f['op']} {f['value']}")
    return "，".join(parts) if parts else "全部数据"


def _fmt_money(value: float) -> str:
    if abs(value) >= 10000:
        return f"{value:,.2f} 元（约 {value / 10000:,.2f} 万元）"
    return f"{value:,.2f} 元"


def _compose(sheet_key: str, plan: Dict[str, Any], result: Dict[str, Any]) -> str:
    # 宜搭虚拟表走简化版本
    if sheet_key in YIDA_SHEET_MAP:
        cat = catalog()[sheet_key]
        title = cat["title"]
        time_f = plan.get("time") or {}
        year = time_f.get("year")
        quarter = time_f.get("quarter")
        month = time_f.get("month")
        time_text = ""
        if year and month:
            time_text = f"{year}年{month}月"
        elif year and quarter:
            time_text = f"{year}年第{quarter}季度"
        elif year:
            time_text = f"{year}年"
        cond = []
        for f in plan.get("filters") or []:
            if f["op"] == "contains":
                cond.append(f"项目含「{f['value']}」")
        cond_text = "，".join(cond) if cond else ""
        prefix = f"在「{title}」{('' if not time_text else f'（{time_text}）')}{cond_text}"

        if plan["intent"] == "count":
            value = int(result["rows"][0].get("count") or 0) if result["rows"] else 0
            return f"{prefix} 共 {value} 笔记录。"
        if plan["intent"] == "sum":
            data = result["rows"][0] if result["rows"] else {}
            parts = [f"共 {int(data.get('count') or 0)} 笔"]
            for m in plan["metrics"]:
                labels = {"amount": "金额合计", "contract": "合同额合计", "received": "收票合计", "paid": "付款合计"}
                parts.append(f"{labels.get(m, m)} {_fmt_money(float(data.get(m) or 0))}")
            return f"{prefix}：{'；'.join(parts)}。"
        if plan["intent"] == "group":
            rows = result["rows"]
            if not rows:
                return f"{prefix} 没有匹配的数据。"
            top = rows[0]
            metric = plan["metrics"][0] if plan["metrics"] else "count"
            metric_label = {"amount": "金额", "contract": "合同额", "received": "收票", "paid": "付款"}.get(metric, "笔数")
            val = float(top.get(metric) or 0)
            return (f"{prefix} 按项目统计{metric_label}，共 {len(rows)} 个项目。"
                    f"最高「{top.get('project') or '未填'}」{_fmt_money(val) if metric != 'count' else f'{int(val)} 笔'}。")
        rows = result["rows"]
        if not rows:
            return f"{prefix} 没有匹配的记录。"
        names = [str(r.get("project") or "") for r in rows[:5] if r.get("project")]
        suffix = "等" if len(rows) > 5 else ""
        return f"{prefix} 找到 {len(rows)} 条记录：{'、'.join(names)}{suffix}。"

    sheet = _sheet(sheet_key)
    title = sheet.get("title") or sheet_key
    cond = []
    for f in plan["filters"]:
        label = _metric_label(sheet, f["field"])
        if f["op"] == "eq":
            cond.append(f"{label} = {f['value']}")
        elif f["op"] == "between":
            cond.append(f"{label} 介于 {f['value'][0]} ~ {f['value'][1]}")
        elif f["op"] in ("gte", "lte"):
            cond.append(f"{label} {'≥' if f['op'] == 'gte' else '≤'} {f['value']}")
        else:
            cond.append(f"{label} {f['op']} {f['value']}")
    cond_text = "，".join(cond) if cond else "全部数据"
    note = f"（{plan['time_note']}）" if plan.get("time_note") else ""

    if plan["intent"] == "count":
        value = int(result["rows"][0].get("count") or 0) if result["rows"] else 0
        return f"在「{title}」中，{cond_text}{note} 共 {value} 条记录。"
    if plan["intent"] == "sum":
        data = result["rows"][0] if result["rows"] else {}
        agg = plan.get("agg", "sum")
        agg_word = {"sum": "合计", "avg": "平均", "min": "最小", "max": "最大"}.get(agg, "合计")
        parts = [f"记录数 {int(data.get('count') or 0)} 条"]
        for m in plan["metrics"]:
            parts.append(f"{_metric_label(sheet, m)}{agg_word} {_fmt_money(float(data.get(m) or 0))}")
        return f"在「{title}」中，{cond_text}{note}：{'；'.join(parts)}。"
    if plan["intent"] == "group":
        group_label = _dim_label(sheet, plan["group_by"][0])
        rows = result["rows"]
        if not rows:
            return f"在「{title}」中，{cond_text}{note} 没有匹配的数据。"
        metric = plan["metrics"][0] if plan["metrics"] else "count"
        metric_label = _metric_label(sheet, metric) if metric != "count" else "记录数"
        top = rows[0]
        lines = [f"在「{title}」中，{cond_text}{note} 按「{group_label}」统计{metric_label}，"
                 f"共 {len(rows)} 个分组。其中「{top.get(plan['group_by'][0]) or '未填'}」最高"]
        val = float(top.get(metric) or 0)
        lines.append(f"（{_fmt_money(val) if metric != 'count' else f'{int(val)} 条'}）。")
        return "".join(lines)
    rows = result["rows"]
    if not rows:
        return f"在「{title}」中，{cond_text}{note} 没有匹配的项目。"
    names = [str(r.get(sheet["name_field"]) or r.get(sheet["key_field"]) or "") for r in rows[:5]]
    suffix = "等" if len(rows) > 5 else ""
    return f"在「{title}」中，{cond_text}{note} 找到 {len(rows)} 条记录：{'、'.join(names)}{suffix}。"


# ---------------------------------------------------------------- 通用对话
def _chat_text(messages: List[Dict[str, str]], temperature: float = 0.2,
               num_predict: int = 300, timeout: int = 1800
               ) -> Tuple[Optional[str], Optional[str]]:
    """通用对话调用（按可用模型顺序尝试），用于生成解读文字。

    返回 (content, thinking)。thinking 仅在推理模型（deepseek-r1 等）下非空。
    """
    db = _session()
    try:
        settings = get_settings(db)
    finally:
        db.close()
    url, configured = ollama_config(settings)
    try:
        tags = requests.get(f"{url}/api/tags", timeout=5).json()
        installed = [m.get("name") for m in tags.get("models", [])]
    except Exception:
        return None, None
    if not installed:
        return None, None
    primary = _pick_model(configured, installed)
    ordered: List[str] = []
    for name in [primary] + MODEL_PREFERENCE + sorted(installed):
        if name and name in installed and name not in ordered:
            ordered.append(name)
    for model in ordered:
        try:
            # 自由对话开启思考模式：用户可查看推理过程；若模型不支持 thinking 字段则自动为空
            resp = requests.post(f"{url}/api/chat", json={
                "model": model, "messages": messages, "stream": False, "think": True,
                "options": {"temperature": temperature, "num_predict": num_predict, "num_ctx": 4096},
            }, timeout=timeout)
            msg = resp.json().get("message") or {}
            content = (msg.get("content") or "").strip()
            thinking = (msg.get("thinking") or "").strip()
            if content:
                return content, (thinking or None)
        except Exception:
            continue
    return None, None


def _chat_text_stream(messages: List[Dict[str, str]], ollama_url: str, model: str,
                      temperature: float = 0.7, num_predict: int = 512):
    """流式通用对话：逐块产出 (kind, text_delta)。

    kind ∈ {"thinking", "content", "done"}。用于前端实时显示推理与回答。
    注意：这是生成器，调用方须在请求上下文内先取好 ollama_url 和 model，
    再把它交给 Response 流式输出（生成器在响应迭代时才执行，此时请求 DB 已关闭）。
    """
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "think": True,
        "options": {"temperature": temperature, "num_predict": num_predict, "num_ctx": 4096},
    }
    try:
        with requests.post(f"{ollama_url}/api/chat", json=payload, stream=True, timeout=1800) as resp:
            resp.raise_for_status()
            for raw_line in resp.iter_lines(decode_unicode=True):
                if not raw_line:
                    continue
                import json as _json
                try:
                    chunk = _json.loads(raw_line)
                except Exception:
                    continue
                msg = chunk.get("message") or {}
                think_delta = msg.get("thinking") or ""
                content_delta = msg.get("content") or ""
                if think_delta:
                    yield ("thinking", think_delta)
                if content_delta:
                    yield ("content", content_delta)
                if chunk.get("done"):
                    break
    except Exception as exc:
        yield ("error", f"流式生成失败: {exc}")
    yield ("done", model)


# ---------------------------------------------------------------- 筛选值校验
def norm_text(v: Any) -> str:
    """规范化文本：去空白、转小写，用于不区分大小写的等值比较。"""
    return str(v or "").strip().lower()


def _distinct_values(db, table, field: str, limit: int = 400) -> Optional[List[str]]:
    try:
        rows = db.execute(select(table.c[field]).distinct().limit(limit + 1)).scalars().all()
    except Exception:
        return None
    values = [str(v) for v in rows if v not in (None, "")]
    return values if 0 < len(values) <= limit else None


def _check_filter_values(db, sheet_key: str, plan: Dict[str, Any]) -> Optional[str]:
    """校验文本类筛选值是否真实存在，避免模型编造选项值。"""
    # 宜搭虚拟表和不存在的表直接跳过校验
    if sheet_key.startswith("yida_") or sheet_key not in business_tables():
        return None
    sheet = _sheet(sheet_key)
    table = business_tables()[sheet_key]
    fm = field_map(sheet)
    for f in plan["filters"]:
        if f["op"] not in ("eq", "in"):
            continue
        col_type = (fm.get(f["field"]) or {}).get("type")
        if col_type in ("number", "date"):
            continue
        values = _distinct_values(db, table, f["field"])
        if not values:
            continue
        allowed = {norm_text(v) for v in values}
        asked = f["value"] if isinstance(f["value"], list) else [f["value"]]
        bad = [v for v in asked if norm_text(v) not in allowed]
        if bad:
            label = _metric_label(sheet, f["field"])
            return f"字段「{label}」没有取值 {bad}，实际可选值例如：{'、'.join(values[:8])}"
    return None


def _chart_type(question: str, plan: Dict[str, Any]) -> Optional[str]:
    if plan["intent"] != "group":
        return None
    if any(w in question for w in ("占比", "比例", "构成")):
        return "pie"
    label = _dim_label(_sheet(plan["sheet"]), plan["group_by"][0])
    return "line" if "年" in label else "bar"


def _merge_plans(primary: Dict[str, Any], secondary: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """以模型计划为主，用规则解析结果补齐/纠正明显遗漏（表、分组、指标）。

    小模型经常漏掉「按 X 统计」这类分组意图，用规则的显式关键词兜住，保证准确性。
    """
    if not secondary:
        return primary
    if secondary.get("_explicit_sheet") and secondary["sheet"] != primary["sheet"]:
        primary["sheet"] = secondary["sheet"]
    if primary["intent"] != "group" and secondary["intent"] == "group":
        primary["intent"] = "group"
    if not primary["group_by"] and secondary["group_by"]:
        primary["group_by"] = secondary["group_by"]
    if not primary["metrics"] and secondary["metrics"]:
        primary["metrics"] = secondary["metrics"]
    # 时间条件：模型漏掉明确的年份时，用规则抽出的年份兜住
    existing = {f["field"] for f in primary["filters"]}
    for item in secondary["filters"]:
        if item["field"] not in existing:
            primary["filters"].append(item)
    if primary["intent"] == "group" and not primary["group_by"]:
        primary["intent"] = "count"
    return primary


# ---------------------------------------------------------------- 多轮上下文补丁
METRIC_HINTS = (
    "合同额", "合同金额", "合同价", "金额", "开票", "回款", "收款", "尾款",
    "产值", "成本", "利润", "费用", "发票", "付款",
)
COUNT_HINTS = ("数量", "个数", "几个", "多少个", "多少", "笔数", "条数", "项目数", "记录数")
TIME_HINTS = ("今年", "去年", "前年", "本年", "明年", "年度", "季度", "月", "年")


def _negated_terms(text: str) -> List[str]:
    """提取“不是 X / 不要 X / 排除 X”里的 X，用于避免继承被用户否定的条件。"""
    terms: List[str] = []
    for m in re.finditer(r"(?:不是|不要|排除|去掉|不看)\s*([^，,。；;、]+)", text or ""):
        term = m.group(1).strip()
        if term:
            terms.append(term)
    return terms


def _apply_followup_patch(plan: Dict[str, Any], prev: Optional[Dict[str, Any]],
                          question: str) -> Dict[str, Any]:
    """把“上一轮校验后的计划”确定性继承到本轮计划上。

    规则：用户本轮没提到的条件保持不变；用户明确提到的指标/时间以本轮为准；
    被“不是/不要/排除”否定的上一轮条件不再继承。
    """
    if not prev or not prev.get("sheet") or prev.get("sheet") != plan.get("sheet"):
        return plan
    text = question or ""
    has_metric = any(w in text for w in METRIC_HINTS)
    has_count = any(w in text for w in COUNT_HINTS)
    has_time = any(w in text for w in TIME_HINTS)

    # 1) 时间：本轮未提时间且模型没给出年份 → 继承上一轮
    time_part = plan.get("time") or {}
    if not has_time and not time_part.get("year") and prev.get("time"):
        plan["time"] = dict(prev.get("time") or {})

    # 2) 指标/聚合：本轮未提指标 → 继承上一轮；明确问数量 → 计数
    if has_metric:
        pass  # 以模型本轮解析为准
    elif has_count:
        plan["metrics"] = []
        plan["agg"] = "count"
        if plan.get("intent") not in ("group", "list"):
            plan["intent"] = "count"
    else:
        plan["metrics"] = list(prev.get("metrics") or [])
        plan["agg"] = prev.get("agg") or ("sum" if plan["metrics"] else "count")
        if plan.get("intent") == "sum" and not plan["metrics"]:
            plan["intent"] = "count"

    # 3) 筛选：补全模型漏掉的上一轮条件，但不覆盖同字段的新条件
    negated = _negated_terms(text)
    filters = [dict(f) for f in plan.get("filters") or [] if isinstance(f, dict)]
    by_field = {f.get("field") for f in filters}
    keys = {_filter_key(f) for f in filters}
    prev_sheet = _sheet(prev["sheet"])
    time_spec = SHEET_TIME.get(plan.get("sheet")) or {}
    time_fields = {time_spec.get("year"), time_spec.get("date")}
    new_year = (plan.get("time") or {}).get("year")
    for pf in prev.get("filters") or []:
        if not isinstance(pf, dict):
            continue
        field = pf.get("field")
        value = str(pf.get("value") or "")
        label = _metric_label(prev_sheet, field) if field else ""
        if any(t and (t in value or value in t or t == label or t in label) for t in negated):
            continue
        if field in time_fields:
            # 用户本轮提到时间 → 以本轮时间为准，不继承上一轮年份/日期条件
            if has_time:
                continue
            if field == time_spec.get("year") and new_year is not None \
                    and str(pf.get("value")) != str(new_year):
                continue
        if field in by_field:
            continue
        if _filter_key(pf) not in keys:
            filters.append(dict(pf))
            keys.add(_filter_key(pf))
            by_field.add(field)
    plan["filters"] = _dedupe_filters(filters)

    # 4) 分组：追问里没有分组意图时，继承上一轮分组
    has_group = any(w in text for w in ("按", "各", "分组", "分别", "每个", "排名")) \
        or bool(re.search(r"前\s*\d+", text))
    if not has_group and not plan.get("group_by") and prev.get("group_by"):
        plan["group_by"] = list(prev["group_by"])
        if plan.get("intent") not in ("list",):
            plan["intent"] = "group"
    return plan


def _drop_pinned_groups(plan: Dict[str, Any]) -> Dict[str, Any]:
    """删除已被 eq 筛选固定的分组字段。

    例如“发包单位=某单位”同时 group_by=发包单位，分组只会剩一行，属于冗余条件。
    """
    groups = list(plan.get("group_by") or [])
    if not groups:
        return plan
    pinned = {f.get("field") for f in plan.get("filters") or [] if f.get("op") == "eq"}
    kept = [g for g in groups if g not in pinned]
    if kept != groups:
        plan["group_by"] = kept
        if not kept:
            plan["intent"] = "sum" if plan.get("metrics") else "count"
    return plan


def _prev_plan_from_history(chat_history: List[Dict[str, str]],
                            today: date) -> Optional[Dict[str, Any]]:
    """从对话历史中确定性重建上一轮的查询计划（不额外调用模型）。"""
    last_user_q = ""
    last_answer = ""
    for i in range(len(chat_history) - 1, -1, -1):
        h = chat_history[i]
        if not isinstance(h, dict):
            continue
        role = h.get("role")
        if role == "user" and not last_user_q:
            last_user_q = h.get("content", "") or ""
        elif role == "assistant" and not last_answer:
            last_answer = h.get("content", "") or ""
        if last_user_q and last_answer:
            break
    if not last_user_q:
        return None

    plan: Optional[Dict[str, Any]] = None
    try:
        rule = _rule_plan(last_user_q, today)
        if rule and rule.get("sheet") in SHEET_KEYS:
            try:
                entities = _resolve_entities(last_user_q, rule["sheet"])
            except Exception:
                entities = []
            if entities:
                _merge_entity_filters(rule, entities)
            validated, _err = _validate_plan(rule)
            if validated:
                plan = dict(validated)
    except Exception:
        plan = None

    if plan is None:
        plan = {"sheet": None}
    plan["context_question"] = last_user_q
    plan["context_answer"] = last_answer[:300]
    return plan


def _narrate(question: str, sheet_key: str, sheet_title: str, cond_text: str,
             rows: List[Dict[str, Any]], fallback: str) -> Tuple[str, str]:
    """用模型把查询结果写成 2-3 句结论；数字必须能在事实中原样找到，否则回退模板。"""
    metric_fields = set()
    if sheet_key in SHEET_KEYS:
        metric_fields = {m["field"] for m in _sheet(sheet_key).get("metrics", [])}
    elif sheet_key in YIDA_SHEET_MAP:
        metric_fields = {m["field"] for m in catalog()[sheet_key].get("metrics", [])}
    display_rows = []
    for row in rows[:10]:
        item: Dict[str, Any] = {}
        for k, v in row.items():
            if v is None:
                item[k] = None
            elif k == "count":
                item[k] = int(v)
            elif k in metric_fields and isinstance(v, (int, float)):
                item[k] = f"{v:,.2f} 元"
            elif isinstance(v, float) and v.is_integer():
                item[k] = int(v)
            else:
                item[k] = v
        display_rows.append(item)
    facts = {
        "问题": question,
        "数据表": sheet_title,
        "筛选条件": cond_text,
        "查询结果": display_rows,
    }
    messages = [
        {"role": "system",
         "content": "你是数据分析助手。请根据给定事实写 2-3 句中文结论。"
                    "只依据事实中的字段含义作答：count/记录数是条数，不是金额。"
                    "数字必须原样引用事实中的值，禁止换算单位、禁止四舍五入、禁止补充事实里没有的数字。"
                    "直接输出结论文字，不要 JSON，不要解释过程。"},
        {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
    ]
    text, _thinking = _chat_text(messages, temperature=0.1, num_predict=220)
    if not text:
        return fallback, "template"
    # 反幻觉校验：结论里出现的每个数字都必须能在事实中找到
    facts_text = json.dumps(facts, ensure_ascii=False).replace(",", "")
    numbers = re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))
    for number in numbers:
        if number not in facts_text:
            return fallback, "template"
    return text, "llm"


# ---------------------------------------------------------------- ReAct 多步报告智能体
REPORT_KEYWORDS = ("报告", "总结", "分析", "概况", "情况", "盘点", "回顾")

def _is_report_question(question: str) -> bool:
    """判断是否为报告类问题（需要多步查询综合）。

    优化：不仅看关键词，还让模型判断问题复杂度（避免误触发）。
    """
    # 强信号关键词（直接触发）
    STRONG_HINTS = ("报告", "总结报告", "分析报告", "盘点报告", "回顾报告")
    if any(k in question for k in STRONG_HINTS):
        return True
    # 弱信号关键词（需要模型二次判断）
    WEAK_HINTS = ("总结", "分析", "概况", "情况", "盘点", "回顾")
    if not any(k in question for k in WEAK_HINTS):
        return False
    # 简单问题排除（"分析"可能是"分析某个项目"这种简单查询）
    SIMPLE_HINTS = ("是多少", "有几个", "列出", "哪个最多", "排名", "明细")
    if any(k in question for k in SIMPLE_HINTS) and not any(k in question for k in STRONG_HINTS):
        return False
    return True


def _plan_report_queries(question: str, today_str: str) -> List[Dict[str, Any]]:
    """让模型输出多步查询计划数组（ReAct: 拆解任务）。"""
    db = _session()
    try:
        settings = get_settings(db)
    finally:
        db.close()
    url, configured = ollama_config(settings)
    try:
        tags = requests.get(f"{url}/api/tags", timeout=5).json()
        installed = [m.get("name") for m in tags.get("models", [])]
    except Exception:
        print("[ReAct] 无法连接 Ollama")
        return []
    if not installed:
        print("[ReAct] Ollama 无可用模型")
        return []
    primary = _pick_model(configured, installed)
    cat = catalog()
    schema_hint = {
        key: {
            "title": v["title"],
            "metrics": {m["label"]: m["field"] for m in v["metrics"]},
            "dimensions": {d["label"]: d["field"] for d in v["dimensions"]},
        }
        for key, v in cat.items()
        if key not in ("yida_invoice", "yida_payment", "yida_purchase")  # 报告优先用本地汇总
    }
    system = (
        "你是报告生成助手。把用户的报告需求拆解成多个独立的查询计划，组成 JSON 数组。\n"
        f"今天是 {today_str}。\n"
        f"可用数据表：{json.dumps(schema_hint, ensure_ascii=False)}\n"
        "输出格式：\n"
        '{"queries": [{"sheet":"projects","intent":"count|sum|group|list",'
        '"metrics":["字段名"],"group_by":["字段名"],'
        '"time":{"year":null,"quarter":null,"month":null},'
        '"filters":[{"field":"字段名","op":"eq|ne|contains","value":"值"}],'
        '"limit":10,"purpose":"这一步要查什么" }]}\n'
        "规则：\n"
        "1. count 只用于统计项目数量，返回的是记录条数（整数）；\n"
        "2. 金额指标（合同额/开票/回款/尾款）必须用 sum，并在 metrics 中指定对应字段名；\n"
        "3. 分布类问题（按状态/按部门）必须用 group，并在 group_by 中指定分组字段；\n"
        "4. 每个查询必须有 purpose 字段说明目的；\n"
        "5. 年份按「今年」= 当前年；\n"
        "6. 只输出 JSON，不要解释。"
    )
    payload = {
        "model": primary, "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": question},
        ],
        "stream": False, "format": "json", "think": True,
        "options": {"temperature": 0, "num_predict": 1200, "num_ctx": 4096},
    }
    try:
        resp = requests.post(f"{url}/api/chat", json=payload, timeout=1800)
        data = resp.json()
        msg = data.get("message") or {}
        content = (msg.get("content") or "").strip()
        print(f"[ReAct] 模型 {primary} 返回 content 长度: {len(content)}")
        if not content and msg.get("thinking"):
            # 推理模型可能把 JSON 输出到 thinking 里
            content = msg.get("thinking", "")
            print(f"[ReAct] 从 thinking 提取 content，长度: {len(content)}")
    except Exception as e:
        print(f"[ReAct] 请求异常: {e}")
        return []
    plan = _extract_json(content)
    if not plan:
        print(f"[ReAct] JSON 解析失败，content 前 200 字: {content[:200]}")
        return []
    queries = plan.get("queries") or []
    print(f"[ReAct] 拆解出 {len(queries)} 个查询")
    # 自动修正：金额类 purpose 但 intent=count 的，改为 sum
    AMOUNT_KEYWORDS = ("合同额", "开票", "回款", "尾款", "金额", "产值", "未回款")
    AMOUNT_FIELD_MAP = {
        "合同额": "c_k", "开票": "c_n", "回款": "c_o", "尾款": "c_p", "未回款": "c_r",
        "产值": "c_n", "金额": "c_k",
    }
    for q in queries:
        purpose = q.get("purpose", "")
        has_amount_kw = any(k in purpose for k in AMOUNT_KEYWORDS)
        if has_amount_kw and q.get("intent") == "count":
            # 自动修正为 sum
            q["intent"] = "sum"
            # 猜测对应字段
            for kw, field in AMOUNT_FIELD_MAP.items():
                if kw in purpose:
                    q["metrics"] = [field]
                    break
            if not q.get("metrics"):
                q["metrics"] = ["c_k"]
            print(f"[ReAct] 自动修正: '{purpose}' count→sum, metrics={q['metrics']}")
    return [q for q in queries if isinstance(q, dict) and q.get("sheet")][:8]


def _execute_report_queries(queries: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """依次执行多步查询，返回 (results, tables)。

    注意：SQLAlchemy session 不是线程安全的，必须串行执行。
    """
    results_summary: List[Dict[str, Any]] = []
    tables: List[Dict[str, Any]] = []

    for plan in queries:
        validated, _ = _validate_plan(plan)
        if not validated:
            results_summary.append({"purpose": plan.get("purpose", ""), "skipped": True})
            continue
        db = _session()
        try:
            result = _execute(db, validated["sheet"], validated)
        except Exception as exc:
            results_summary.append({"purpose": plan.get("purpose", ""), "error": str(exc)})
            continue
        finally:
            db.close()
        sheet = _sheet(validated["sheet"])
        rows = result["rows"][:20]  # 放宽到 20 行，避免截断分布数据
        item = {
            "purpose": plan.get("purpose", ""),
            "sheet": sheet.get("title"),
            "rows": rows,
        }
        results_summary.append(item)
        tables.append({
            "title": plan.get("purpose", "") or sheet.get("title", ""),
            "columns": result["columns"],
            "rows": rows,
        })
    return results_summary, tables


# ReAct 缓存（24 小时）
_REPORT_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_REPORT_CACHE_TTL = 24 * 3600  # 24 小时


def _cache_key(question: str) -> str:
    """生成缓存键：问题归一化"""
    return re.sub(r"\s+", "", question.strip().lower())


def _get_cached_report(question: str) -> Optional[Dict[str, Any]]:
    """优化 3：读取缓存的报告结果"""
    key = _cache_key(question)
    entry = _REPORT_CACHE.get(key)
    if not entry:
        return None
    timestamp, result = entry
    if time.time() - timestamp > _REPORT_CACHE_TTL:
        _REPORT_CACHE.pop(key, None)
        return None
    return result


def _set_cached_report(question: str, result: Dict[str, Any]) -> None:
    """优化 3：写入缓存"""
    key = _cache_key(question)
    _REPORT_CACHE[key] = (time.time(), result)


def _write_report(question: str, results: List[Dict[str, Any]]) -> str:
    """基于多步查询结果，让模型写一份综合报告。"""
    # 提取所有真实数字（用于反幻觉校验）
    all_numbers: List[str] = []
    for r in results:
        for row in r.get("rows", []):
            for k, v in row.items():
                if isinstance(v, (int, float)):
                    all_numbers.append(str(v))
                    all_numbers.append(str(v).replace('.0', ''))  # 兼容 99.0 和 99
    facts = {
        "用户问题": question,
        "各步骤查询结果": results,
        "可用的真实数字列表": all_numbers,
    }
    messages = [
        {"role": "system",
         "content": "你是项目分析助手。根据多个查询结果写一份综合总结报告，300 字以内。"
                    "**严格禁止**：所有数字必须能在「可用的真实数字列表」中找到，禁止编造、换算单位、四舍五入。"
                    "如果某个指标没有查询数据，就写「未统计」，不要用其他数字代替。"
                    "结构：总览 → 关键指标 → 分布特征 → 简要建议。"
                    "直接输出报告正文，不要 JSON，不要解释过程。"},
        {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
    ]
    text, _thinking = _chat_text(messages, temperature=0.2, num_predict=800, timeout=1800)
    if not text:
        return "（模型生成失败，以下是原始查询结果汇总）\n" + "\n".join(
            f"【{r.get('purpose', '')}】{r.get('rows')}" for r in results if r.get("rows")
        )
    # 反幻觉校验：报告中的数字必须在真实数字列表中
    import re
    report_numbers = re.findall(r'[\d,]+\.?\d*', text)
    for num in report_numbers:
        clean = num.replace(',', '')
        # 跳过百分比、年份、小数位数等
        if clean.endswith('%') or len(clean) == 4 and clean.startswith('20'):
            continue
        if clean not in all_numbers:
            text = text.replace(num, f"⚠️{num}")
    return text


# ---------------------------------------------------------------- 对外入口


# ====================================================================
# 新增：安全 SQL 直执行器（用于复杂 JOIN 查询）
# ====================================================================

# 允许执行的表白名单
ALLOWED_TABLES = {"projects", "project_ledger", "fb_services", "multi_contracts"}

# 禁止的 SQL 关键字（防止破坏数据库）
FORBIDDEN_KEYWORDS = (
    "insert", "update", "delete", "drop", "alter", "create",
    "replace", "truncate", "grant", "revoke", "exec", "execute",
    "pragma", "attach", "detach", "vacuum",
)


def _validate_raw_sql(sql: str) -> Tuple[bool, str]:
    """校验 SQL 安全性，返回 (是否安全, 错误原因)"""
    sql_lower = sql.lower().strip()

    # 必须以 SELECT 开头
    if not sql_lower.startswith("select"):
        return False, "只允许 SELECT 查询"

    # 禁止分号（防止多语句注入）
    if ";" in sql_lower[sql_lower.index("select") + 6:]:
        # 只允许末尾一个分号
        parts = sql_lower.split(";")
        if len([p for p in parts if p.strip()]) > 1:
            return False, "不允许多语句执行"

    # 检查禁止关键字
    for kw in FORBIDDEN_KEYWORDS:
        # 用单词边界匹配，避免误伤 "selection" 之类
        import re
        if re.search(rf'\b{kw}\b', sql_lower):
            return False, f"禁止使用关键字: {kw.upper()}"

    # 检查表是否在白名单
    import re
    tables_found = re.findall(r'(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)', sql_lower)
    for t in tables_found:
        if t not in ALLOWED_TABLES:
            return False, f"不允许访问表: {t}"

    return True, ""


def _execute_raw_sql(sql: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], str]:
    """执行只读 SQL，返回 (rows, columns, error)

    使用独立只读连接（mode=ro），不使用连接池 session，避免 PRAGMA 污染池化连接。
    """
    safe, reason = _validate_raw_sql(sql)
    if not safe:
        return [], [], f"SQL 校验失败: {reason}"

    from sqlalchemy import create_engine, text
    from .config import DB_PATH

    # 独立只读连接，不复用连接池，执行后立即销毁
    ro_engine = create_engine(
        f"sqlite:///{DB_PATH}",
        connect_args={"check_same_thread": False, "mode": "ro"},
        future=True,
    )
    try:
        with ro_engine.connect() as conn:
            result = conn.execute(text(sql))

            # 提取列名
            columns = [{"key": c[0], "label": c[0], "type": "text"} for c in result.cursor.description]

            # 提取行（限制最多 500 行）
            rows = []
            for row in result.fetchmany(500):
                rows.append({c[0]: row[i] for i, c in enumerate(result.cursor.description)})

            return rows, columns, ""
    except Exception as exc:
        return [], [], f"SQL 执行错误: {exc}"
    finally:
        ro_engine.dispose()


# 复杂查询的 schema 描述（喂给 SQL 模型）
COMPLEX_SCHEMA_HINT = """
可用数据库表：

1. projects（承接项目总表）
   - id: 项目ID（整数）
   - c_a: 项目编号（文本，如 "SC2026-001"）
   - c_e: 发包单位（甲方名称）
   - c_f: 合同状态（已签订/未签订/已寄出）
   - c_g: 签订日期（日期，格式 YYYY-MM-DD）
   - c_k: 合同额（数值）
   - c_l: 承接年份（文本，从项目编号截取，如 "2026"）
   - c_n: 开票金额（数值，全年汇总）
   - c_o: 回款金额（数值，全年汇总）
   - c_bz: 执行部门（文本）

2. project_ledger（开票回款明细表）
   - id: 记录ID
   - project_id: 关联 projects.id（整数）
   - sheet_key: 所属表（文本，如 "projects"）
   - type: 类型（'invoice'=开票, 'payment'=回款）
   - amount: 金额（数值）
   - occurred_at: 发生日期（日期，格式 YYYY-MM-DD）
   - year: 年份（整数）

3. fb_services（分包/采购服务表）
4. multi_contracts（多子项/子合同表）

查询示例：
- 按季度统计：strftime('%Y-%m', l.occurred_at) = '2026-01'
- 按类型筛选：l.type = 'invoice' 或 'payment'
- 关联项目：JOIN projects p ON p.id = l.project_id
- 按甲方筛选：p.c_e LIKE '%关键词%'
"""


def _generate_complex_sql(question: str, model: str) -> str:
    """用 SQL 专用模型生成复杂查询的 SQL"""
    # 正确获取 ollama URL（get_settings 需要 db session 参数）
    db = _session()
    try:
        settings = get_settings(db)
    finally:
        db.close()
    url, _ = ollama_config(settings)

    system = (
        "你是 SQL 生成助手。把用户的中文问题转换成只读 SELECT SQL。\n"
        f"数据库 schema：{COMPLEX_SCHEMA_HINT}\n"
        "规则：\n"
        "1. 只生成 SELECT 语句，禁止任何修改操作\n"
        "2. 使用 SQLite 语法（strftime、LIKE 等）\n"
        "3. 涉及开票回款明细时必须 JOIN project_ledger\n"
        "4. 一季度 = 1-3 月，二季度 = 4-6 月，以此类推\n"
        "5. 只输出 SQL 本身，不要解释，不要 markdown 代码块\n"
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": question},
    ]
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "think": False,
        "options": {"temperature": 0.1, "num_predict": 512, "timeout": 120000},
    }
    try:
        resp = requests.post(f"{url}/api/chat", json=payload, timeout=130)
        resp.raise_for_status()
        content = resp.json()["message"]["content"]
        # 清理 markdown 代码块
        sql = re.sub(r'```sql\s*|```\s*', '', content).strip()
        return sql
    except Exception as exc:
        print(f"[SQL-Gen] 模型生成 SQL 失败: {exc}")
        return ""


# ====================================================================


def _run_report_template(year: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """硬编码年度报告模板：直接用 SQL 查询真实数据，不依赖模型拆解。

    返回 (results_summary, tables)
    """
    from sqlalchemy import func, text

    db = _session()
    projects = _sheet("projects")["table"]
    results: List[Dict[str, Any]] = []
    tables: List[Dict[str, Any]] = []

    def add_result(purpose: str, rows: List[Dict], columns: List = None):
        results.append({"purpose": purpose, "rows": rows})
        if columns:
            tables.append({"title": purpose, "columns": columns, "rows": rows})

    try:
        # 1. 项目总数
        total = db.query(func.count(projects.c.id)).filter(
            func.substr(projects.c.c_l, 1, 4) == str(year)
        ).scalar() or 0
        add_result("项目总数", [{"项目数": total}], [{"key": "项目数", "label": "项目数", "type": "text"}])

        # 2. 合同额合计
        contract_sum = db.query(
            func.coalesce(func.sum(projects.c.c_k), 0)
        ).filter(
            func.substr(projects.c.c_l, 1, 4) == str(year),
        ).scalar() or 0
        add_result("合同额合计", [{"合同额": round(float(contract_sum), 2)}],
                  [{"key": "合同额", "label": "合同额", "type": "money"}])

        # 3. 开票金额合计
        invoice_sum = db.query(
            func.coalesce(func.sum(projects.c.c_n), 0)
        ).filter(
            func.substr(projects.c.c_l, 1, 4) == str(year),
        ).scalar() or 0
        add_result("开票金额合计", [{"开票金额": round(float(invoice_sum), 2)}],
                  [{"key": "开票金额", "label": "开票金额", "type": "money"}])

        # 4. 回款金额合计
        payment_sum = db.query(
            func.coalesce(func.sum(projects.c.c_o), 0)
        ).filter(
            func.substr(projects.c.c_l, 1, 4) == str(year),
        ).scalar() or 0
        add_result("回款金额合计", [{"回款金额": round(float(payment_sum), 2)}],
                  [{"key": "回款金额", "label": "回款金额", "type": "money"}])

        # 5. 尾款金额合计
        tail_sum = db.query(
            func.coalesce(func.sum(projects.c.c_p), 0)
        ).filter(
            func.substr(projects.c.c_l, 1, 4) == str(year),
        ).scalar() or 0
        add_result("尾款金额合计", [{"尾款金额": round(float(tail_sum), 2)}],
                  [{"key": "尾款金额", "label": "尾款金额", "type": "money"}])

        # 6. 开票未回款金额
        unpaid_sum = db.query(
            func.coalesce(func.sum(projects.c.c_r), 0)
        ).filter(
            func.substr(projects.c.c_l, 1, 4) == str(year),
        ).scalar() or 0
        add_result("开票未回款金额", [{"未回款金额": round(float(unpaid_sum), 2)}],
                  [{"key": "未回款金额", "label": "未回款金额", "type": "money"}])

        # 7. 按合同状态分布
        status_rows = db.query(
            projects.c.c_f, func.count(projects.c.id).label("cnt")
        ).filter(
            func.substr(projects.c.c_l, 1, 4) == str(year),
        ).group_by(projects.c.c_f).all()
        status_data = [{"合同状态": r[0] or "未填写", "项目数": r[1]} for r in status_rows]
        add_result("按合同状态分布", status_data,
                  [{"key": "合同状态", "label": "合同状态", "type": "text"},
                   {"key": "项目数", "label": "项目数", "type": "text"}])

        # 8. 按执行部门分布（合同额）
        dept_rows = db.query(
            projects.c.c_bz, func.count(projects.c.id).label("cnt"),
            func.coalesce(func.sum(projects.c.c_k), 0).label("amount")
        ).filter(
            func.substr(projects.c.c_l, 1, 4) == str(year),
        ).group_by(projects.c.c_bz).order_by(text("amount DESC")).limit(10).all()
        dept_data = [{"执行部门": r[0] or "未填写", "项目数": r[1], "合同额": round(float(r[2]), 2)} for r in dept_rows]
        add_result("按执行部门分布", dept_data,
                  [{"key": "执行部门", "label": "执行部门", "type": "text"},
                   {"key": "项目数", "label": "项目数", "type": "text"},
                   {"key": "合同额", "label": "合同额", "type": "money"}])

        print(f"[ReAct] 硬编码模板查询完成: {len(results)} 步")
        for r in results:
            print(f"  - {r['purpose']}: {r['rows']}")

    except Exception as exc:
        print(f"[ReAct] 模板查询异常: {exc}")
    finally:
        db.close()

    return results, tables


def ask(question: str, use_llm: bool = True, narrate: bool = False,
        history: Optional[List[Dict[str, str]]] = None,
        prev_plan: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    started = time.time()
    today = date.today()
    status = ollama_status()
    source = "rule"
    degraded = False
    validated: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    used_model: Optional[str] = None
    # 对话历史：保留最近 10 轮（20 条消息）
    chat_history = (history or [])[-20:]

    # 前置闸门：系统/配置类问题不走数据查询，直接自由对话
    SYSTEM_QUESTION_HINTS = (
        "大模型", "什么模型", "用的什么模型", "ollama", "配置",
        "系统信息", "你是谁", "你能做什么", "帮助", "功能介绍",
        "模型名称", "当前模型", "切换模型",
    )
    # 问候/闲聊关键词（直接走自由对话，不让 LLM 解析为查询计划）
    CHITCHAT_HINTS = (
        "你好", "您好", "hi", "hello", "早上好", "下午好", "晚上好",
        "在吗", "在不在", "谢谢", "感谢", "再见", "拜拜",
    )
    # 业务关键词：不含任何业务词的问题，直接走自由对话
    BUSINESS_HINTS = (
        "项目", "合同", "金额", "开票", "回款", "尾款", "统计", "合计",
        "汇总", "排名", "多少", "几个", "发票", "付款", "收款", "产值",
        "部门", "状态", "年份", "季度", "月度", "月度", "宜搭", "钉钉",
        "甲方", "发包", "预算", "成本", "利润", "客户", "供应商",
        "sheet", "表", "查询", "列出", "显示", "查看",
    )
    is_system_question = any(h in question.lower() for h in SYSTEM_QUESTION_HINTS)
    is_chitchat = any(h in question.lower() for h in CHITCHAT_HINTS)
    has_business_word = any(h in question for h in BUSINESS_HINTS)

    # 追问识别：带指代/省略/接续词，且上一轮存在对话历史 → 不被业务词闸门拦截
    FOLLOWUP_HINTS = ("那", "再", "这个", "它", "上面", "刚才", "其中", "只看", "换成",
                      "去年呢", "按月", "按季度", "按部门", "拆开", "明细呢", "排名呢",
                      "多少呢", "怎么样", "如何", "还有", "另外", "如果",
                      # 纠正句式
                      "不是", "而是", "应该是", "改为", "重新", "分组依据", "按...重新",
                      "不对", "错了", "修正")
    is_followup = any(h in question for h in FOLLOWUP_HINTS) and len(chat_history) >= 2

    # 闲聊 → 直接自由对话；追问（即使无业务词）→ 走数据查询分支
    if is_chitchat:
        is_system_question = True
        print(f"[Gate] 问题='{question}' 命中闲聊，直接自由对话")
    elif not has_business_word and not is_followup:
        is_system_question = True
        print(f"[Gate] 问题='{question}' 无业务词且非追问，直接自由对话")
    elif is_followup:
        # 追问场景：从历史中提取上一轮的结构化计划
        print(f"[Followup] 问题='{question}' 命中追问词，上下文历史 {len(chat_history)} 条")

    # ReAct 报告分支：识别"报告/总结"类问题，走多步查询智能体
    is_report = _is_report_question(question)
    print(f"[ReAct] 问题='{question}' 是否报告类={is_report} online={status.get('online')} use_llm={use_llm}")

    # 复杂查询分支：检测含"季度/月度/按公司/JOIN"等关键词，走 SQL 直生成
    COMPLEX_HINTS = ("一季度", "二季度", "三季度", "四季度", "季度", "按季度", "月度", "每月", "每月开票", "某公司", "某甲方", "某个项目")
    is_complex = any(h in question for h in COMPLEX_HINTS)
    print(f"[SQL-Gen] 问题='{question}' 是否复杂查询={is_complex}")

    # 规则快速通道：高置信度的简单标量统计直接执行，避免等待本地大模型（CPU 上可能要数分钟）
    if not is_system_question and not is_report:
        fast_plan = _rule_fast_plan(question, today, is_followup)
        if fast_plan:
            validated = fast_plan
            source = "rule_fast"
            degraded = False
            print(f"[FastRule] 规则快速解析: sheet={validated.get('sheet')} "
                  f"intent={validated.get('intent')} agg={validated.get('agg')} "
                  f"filters={len(validated.get('filters') or [])}")

    # 模式化规则引擎：覆盖排名/分组/计数/明细等高频场景，毫秒级、确定性
    # （放在 is_complex 拦截之前，避免"一季度+单位+多指标"组合被抢先走 SQL-Gen）
    if not validated and not is_system_question and not is_report and not is_followup:
        try:
            from . import rules_engine
            eng_plan, rule_id, eng_ms = rules_engine.match(question, today)
        except Exception as exc:
            eng_plan, rule_id, eng_ms = None, None, 0
            print(f"[RulesEngine] 规则引擎异常: {exc}")
        # 固定规则未命中时，尝试通用动态字段解析器（支持任意字段组合/多指标）
        if not eng_plan:
            try:
                from . import rules_engine
                sheet_def = _sheet("projects")
                dyn = rules_engine.dynamic_parse(
                    question, today,
                    sheet_def.get("dimensions", []),
                    sheet_def.get("metrics", []),
                )
                if dyn:
                    eng_plan, rule_id, eng_ms = dyn, "R0_DYNAMIC", 0
                    print(f"[RulesEngine] 动态解析: 指标={dyn.get('_picked_metric_labels')} "
                          f"维度={dyn.get('_picked_dim_labels')} intent={dyn.get('intent')}")
            except Exception as exc:
                print(f"[RulesEngine] 动态解析异常: {exc}")
        if eng_plan:
            validated2, err2 = _validate_plan(eng_plan)
            if validated2:
                validated2 = _drop_pinned_groups(validated2)
                validated = validated2
                source = f"rules:{rule_id}"
                degraded = False
                print(f"[RulesEngine] 命中 {rule_id} ({eng_ms}ms): sheet={validated.get('sheet')} "
                      f"intent={validated.get('intent')} group_by={validated.get('group_by')} "
                      f"metrics={validated.get('metrics')} filters={len(validated.get('filters') or [])}")

    # ===== 统一实体解析后置步骤：对所有确定性来源（rule_fast / rules）的计划统一生效 =====
    # 把问句里的"某某单位 / 天津市 / 已签订"等实体值确定性补进筛选条件。
    _is_deterministic = bool(validated) and not is_followup and (
        source == "rule_fast" or (isinstance(source, str) and source.startswith("rules:"))
    )
    if _is_deterministic and validated.get("sheet") in SHEET_KEYS:
        try:
            entity_filters = _resolve_entities(question, validated["sheet"])
        except Exception:
            entity_filters = []
        if entity_filters:
            validated = _merge_entity_filters(validated, entity_filters)
            for ef in entity_filters:
                print(f"[Entity] 应用筛选: {ef['field']}={ef['value']}")

    # is_complex 复杂查询的 SQL 生成：仅当规则引擎未命中（validated 仍为空）时才走 LLM-SQL
    # 避免"一季度+单位+多指标"已被规则引擎确定性解析后，又被 SQL-Gen 覆盖
    if use_llm and status.get("online") and not is_system_question and is_complex and not validated:
        try:
            sql_model = "qwen2.5-coder:7b"
            print(f"[SQL-Gen] 使用模型 {sql_model} 生成 SQL...")
            sql = _generate_complex_sql(question, sql_model)
            if sql:
                print(f"[SQL-Gen] 生成的 SQL: {sql[:200]}")
                rows, columns, err = _execute_raw_sql(sql)
                if err:
                    print(f"[SQL-Gen] 执行错误: {err}")
                else:
                    print(f"[SQL-Gen] 查询返回 {len(rows)} 行")
                    # 用 deepseek 写自然语言总结
                    facts = {"用户问题": question, "SQL": sql, "查询结果": rows[:20]}
                    messages = [
                        {"role": "system",
                         "content": "根据查询结果用中文回答用户问题。数字必须原样引用，禁止编造。如果结果为空，说明没有匹配数据。直接输出答案，不要解释过程。"},
                        {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
                    ]
                    answer, _ = _chat_text(messages, temperature=0.2, num_predict=300, timeout=120)
                    return {
                        "ok": True,
                        "answer": answer or f"查询到 {len(rows)} 条记录",
                        "answer_template": answer,
                        "plan": {"sql": sql},
                        "table": {"columns": columns, "rows": rows[:50]},
                        "chart": None,
                        "source": "sql_direct",
                        "degraded": False,
                        "meta": {
                            "sheet": "SQL 直查询", "sheet_title": "复杂查询（SQL 直生成）",
                            "model": sql_model,
                            "took_ms": int((time.time() - started) * 1000),
                        },
                    }
        except Exception as exc:
            print(f"[SQL-Gen] 复杂查询异常: {exc}")
            pass  # 失败则回退到普通流程

    if use_llm and status.get("online") and not is_system_question and is_report:
        # 优化 3：先查缓存
        cached = _get_cached_report(question)
        if cached:
            return cached
        try:
            # 硬编码报告模板：直接用 SQL 查询真实数据，不依赖模型拆解
            year = today.year
            results, tables = _run_report_template(year)
            if results:
                report_text = _write_report(question, results)
                final_result = {
                    "ok": True,
                    "answer": report_text,
                    "answer_template": report_text,
                    "narrative_source": "report_template",
                    "plan": None,
                    "table": {"columns": tables[0]["columns"] if tables else [], "rows": [r for t in tables for r in t["rows"]]},
                    "chart": None,
                    "source": "report_template",
                    "degraded": False,
                    "meta": {
                        "sheet": "多步查询", "sheet_title": f"年度报告（{len(results)} 步）",
                        "model": status.get("resolved_model"),
                        "took_ms": int((time.time() - started) * 1000),
                        "steps": results,
                    },
                }
                # 优化 3：写入缓存
                _set_cached_report(question, final_result)
                return final_result
        except Exception as exc:
            print(f"[ReAct] 模板执行异常: {exc}")
            pass  # ReAct 失败则回退到普通查询流程

    if not validated and use_llm and status.get("online") and not is_system_question:
        feedback = None
        # 追问场景：优先使用前端回传的上一轮“校验后的结构化计划”；
        # 没有回传时，从历史确定性重建（不额外调用模型）。
        context_plan: Optional[Dict[str, Any]] = None
        if is_followup and chat_history:
            rebuilt = _prev_plan_from_history(chat_history, today)
            if isinstance(prev_plan, dict) and prev_plan.get("sheet") in SHEET_KEYS:
                context_plan = dict(prev_plan)
                if rebuilt:
                    context_plan.setdefault("context_question", rebuilt.get("context_question"))
                    context_plan.setdefault("context_answer", rebuilt.get("context_answer"))
            else:
                context_plan = rebuilt
            if context_plan:
                print(f"[Followup] 上一轮计划: sheet={context_plan.get('sheet')} "
                      f"question={(context_plan.get('context_question') or '')[:60]}")
        for _ in range(2):
            plan = _ask_model(question, today.isoformat(), feedback, prev_plan=context_plan)
            if not plan:
                break
            # 多轮：在模型输出上做确定性的继承/纠正补丁
            if context_plan:
                plan = _apply_followup_patch(plan, context_plan, question)
            # P0-3: 实体解析器——确定性地从问题中提取实体值，并替换模型猜错的维度
            if plan.get("sheet") and plan["sheet"] not in YIDA_SHEET_MAP:
                try:
                    entity_filters = _resolve_entities(question, plan["sheet"])
                except Exception:
                    entity_filters = []
                if entity_filters:
                    _merge_entity_filters(plan, entity_filters)
                    for ef in entity_filters:
                        print(f"[Entity] 应用筛选: {ef['field']}={ef['value']}")
            validated, error = _validate_plan(plan)
            if not validated:
                feedback = error
                continue
            validated = _drop_pinned_groups(validated)
            db = _session()
            try:
                value_problem = _check_filter_values(db, validated["sheet"], validated)
            finally:
                db.close()
            if value_problem:
                validated = None
                feedback = value_problem
                continue
            used_model = plan.get("_model")
            source = "llm"
            break

    # 规则兜底：LLM 返回 sheet=null 但问题含业务词或追问时，用规则解析尝试查询
    if not validated and (has_business_word or is_followup):
        rule_plan = _rule_plan(question, today)
        if rule_plan:
            # 规则路径同样接入实体解析器，避免“今年滁州某单位多少个项目”丢掉单位条件
            if rule_plan.get("sheet") in SHEET_KEYS:
                try:
                    entity_filters = _resolve_entities(question, rule_plan["sheet"])
                except Exception:
                    entity_filters = []
                if entity_filters:
                    _merge_entity_filters(rule_plan, entity_filters)
                    for ef in entity_filters:
                        print(f"[Entity] 规则兜底应用筛选: {ef['field']}={ef['value']}")
            validated, error = _validate_plan(rule_plan)
            if validated:
                validated = _drop_pinned_groups(validated)
                degraded = True
                source = "rule"
                print(f"[Fallback] LLM 未解析出查询计划，规则兜底成功: sheet={validated.get('sheet')}")

    if not validated:
        # 非数据类问题：交给大模型自由回答（拼接历史上下文）
        if use_llm and status.get("online"):
            resolved_model = status.get("resolved_model") or "未知"
            # 构建带历史上下文的消息列表
            chat_messages = [
                {"role": "system",
                 "content": "你是市场部项目管理系统的智能助手。\n"
                            "你具备直接查询本系统数据库的能力（项目、合同、金额、开票、回款等数据），\n"
                            "后端会自动根据你的理解查询真实数据并返回结果，你不需要自己写 SQL 或让用户手动查询。\n"
                            "当用户问数据相关问题时，直接回答即可，不要说'我无法查询数据库'或'请提供 SQL'。\n"
                            "只有当问题确实与业务数据无关时，才给出自由对话式回答。\n"
                            "直接回答用户的问题，不要解释你是谁、不要列举能力清单。\n"
                            f"当前模型：{resolved_model}。"},
            ]
            # 插入历史消息（最近 10 轮）
            for h in chat_history:
                role = h.get("role", "user")
                content = h.get("content", "")
                if role in ("user", "assistant") and content:
                    chat_messages.append({"role": role, "content": content})
            chat_messages.append({"role": "user", "content": question})

            chat_answer, thinking = _chat_text(chat_messages, temperature=0.7, num_predict=300)
            if chat_answer:
                return {
                    "ok": True,
                    "answer": chat_answer,
                    "answer_template": chat_answer,
                    "narrative_source": "llm_chat",
                    "thinking": thinking,
                    "plan": None,
                    "table": None,
                    "chart": None,
                    "source": "llm_chat",
                    "degraded": False,
                    "meta": {
                        "sheet": None, "sheet_title": "自由对话",
                        "model": used_model or status.get("resolved_model"),
                        "took_ms": int((time.time() - started) * 1000),
                    },
                }
        return {
            "ok": False,
            "answer": "抱歉，我现在无法回答这个问题。可以尝试这样问："
                      "「今年合同额合计是多少」「按执行部门统计项目数量」「列出2026年开票的项目」"
                      "，或者直接问我一些工作相关的问题。",
            "hint": ["按年份/季度筛选", "按部门、项目类型、合同状态分组", "合同额、开票、回款、尾款等金额汇总", "也可以直接问其他工作问题"],
            "source": source,
            "degraded": degraded,
            "took_ms": int((time.time() - started) * 1000),
        }

    db = _session()
    try:
        result = _execute(db, validated["sheet"], validated)
    except Exception as exc:
        return {
            "ok": False,
            "answer": f"查询执行失败：{exc}。请尝试换一种说法或补充筛选条件。",
            "source": source, "degraded": degraded,
            "took_ms": int((time.time() - started) * 1000),
        }
    finally:
        db.close()

    sheet = _sheet(validated["sheet"])
    template = _compose(validated["sheet"], validated, result)
    answer = template
    narrative_source = "template"

    # P1 覆盖度校验：问题里点名的实体是否真的落进了筛选条件
    entity_missing: List[str] = []
    if validated["sheet"] not in YIDA_SHEET_MAP:
        try:
            question_entities = _resolve_entities(question, validated["sheet"])
        except Exception:
            question_entities = []
        applied_values = {str(f.get("value")) for f in validated.get("filters", [])}
        entity_missing = [
            str(ef["value"]) for ef in question_entities
            if str(ef["value"]) not in applied_values
        ]

    # P1 语义闸门：问题含"平均/最大/最小"但计划里没有对应数值指标时，不叙述，
    # 避免叙述模型把 count 包装成"平均合同额 99 元"；
    # 实体未被应用或规则降级时同样不叙述，避免把扩大后的结果说成精确答案。
    needs_metric = any(w in question for w in ("平均", "最大", "最小", "avg"))
    has_metric = bool(validated.get("metrics"))
    # 标量计数问题直接返回模板：省一次模型调用，也彻底避免把“条数”包装成金额；
    # 规则快速通道同样跳过叙述，模板本身已经包含准确口径。
    scalar_count = validated.get("intent") == "count" and not has_metric
    skip_narrate = ((needs_metric and not has_metric) or bool(entity_missing)
                    or degraded or scalar_count or source == "rule_fast")
    if narrate and status.get("online") and not skip_narrate:
        cond_text = _cond_text(sheet, validated)
        answer, narrative_source = _narrate(
            question, validated["sheet"], sheet.get("title") or "",
            cond_text, result["rows"], template)

    if entity_missing:
        missing_text = "、".join(dict.fromkeys(entity_missing))
        answer = (f"⚠️ 未能把「{missing_text}」识别为筛选条件，"
                  f"以下结果未按该条件过滤，请确认后再使用。\n\n{answer}")

    chart = result.get("chart")
    if chart:
        chart = {**chart, "type": _chart_type(question, validated) or "bar"}

    # 构建条件 chips 数据（用于前端展示）
    cond_chips: List[str] = []
    cond_chips.append(f"表：{sheet.get('title') or validated['sheet']}")
    time_f = validated.get("time_note")
    if time_f:
        cond_chips.append(f"口径：{time_f}")
    cond_text = _cond_text(sheet, validated)
    if cond_text and cond_text != "全部数据":
        cond_chips.append(f"筛选：{cond_text}")
    if validated.get("group_by"):
        dim_names = [_dim_label(sheet, g) for g in validated["group_by"]]
        cond_chips.append(f"分组：{' / '.join(dim_names)}")
    if validated.get("metrics"):
        metric_names = [_metric_label(sheet, m) for m in validated["metrics"]]
        agg_label = {"sum": "合计", "avg": "平均", "count": "计数", "count_distinct": "去重计数", "min": "最小", "max": "最大"}.get(validated.get("agg"), "合计")
        cond_chips.append(f"指标：{' / '.join(metric_names)}（{agg_label}）")

    # P1 覆盖度校验：问题中提到的实体值是否都落在已应用的筛选条件中
    coverage_warnings: List[str] = []
    applied_values = set()
    for f in validated.get("filters", []):
        v = f.get("value")
        if v:
            applied_values.add(str(v))
    # 检查问题中提到的实体名是否在筛选中
    for entity_filter in validated.get("filters", []):
        pass  # 已通过实体解析器注入的都在 applied_values 中
    # 检查：问题点名了实体但筛选值为空时给警告
    #（实体解析器已在注入时打印日志，这里只做最终展示）

    return {
        "ok": True,
        "answer": answer,
        "answer_template": template,
        "narrative_source": narrative_source,
        "plan": validated,
        "table": {"columns": result["columns"], "rows": result["rows"]},
        "chart": chart,
        "source": source,
        "degraded": degraded,
        "meta": {
            "sheet": validated["sheet"],
            "sheet_title": sheet.get("title") or validated["sheet"],
            "source": source,
            "degraded": degraded,
            "model": used_model,
            "took_ms": int((time.time() - started) * 1000),
            "cond_chips": cond_chips,
        },
    }


# ---------------------------------------------------------------- 报告导出
def build_report_bytes(question: str, payload: Dict[str, Any]) -> bytes:
    """把一次查询结果生成 .docx 报告（数字全部来自查询结果）。"""
    from io import BytesIO

    from docx import Document

    doc = Document()
    doc.add_heading("项目数据统计报告", 0)
    doc.add_paragraph(f"生成时间：{datetime.now():%Y-%m-%d %H:%M}")

    doc.add_heading("一、查询主题", level=1)
    doc.add_paragraph(question or "-")

    plan = payload.get("plan") or {}
    sheet = _sheet(plan["sheet"]) if plan.get("sheet") else {}
    doc.add_heading("二、查询条件与口径", level=1)
    doc.add_paragraph(f"数据表：{sheet.get('title') or '-'}")
    doc.add_paragraph(f"筛选条件：{_cond_text(sheet, plan) if plan else 全部数据}")
    if plan.get("time_note"):
        doc.add_paragraph(f"时间口径：{plan['time_note']}")

    doc.add_heading("三、统计结论", level=1)
    doc.add_paragraph(payload.get("answer") or "-")

    table = payload.get("table") or {}
    if table.get("rows"):
        doc.add_heading("四、数据明细", level=1)
        columns = table["columns"]
        grid = doc.add_table(rows=1, cols=len(columns))
        try:
            grid.style = "Light Grid Accent 1"
        except Exception:
            pass
        for i, col in enumerate(columns):
            grid.rows[0].cells[i].text = str(col.get("title") or "")
        for row in table["rows"][:50]:
            cells = grid.add_row().cells
            for i, col in enumerate(columns):
                value = row.get(col.get("dataIndex"))
                if value is None or value == "":
                    cells[i].text = ""
                elif isinstance(value, float):
                    cells[i].text = f"{value:,.2f}"
                else:
                    cells[i].text = str(value)

    chart = payload.get("chart")
    if chart and chart.get("categories"):
        doc.add_heading("五、图表数据", level=1)
        doc.add_paragraph(f"图表类型：{chart.get('type')}；指标：{chart.get('label')}")
        for category, value in zip(chart["categories"], chart["values"]):
            if isinstance(value, (int, float)):
                doc.add_paragraph(f"{category}：{value:,.2f}", style="List Bullet")
            else:
                doc.add_paragraph(f"{category}：{value}", style="List Bullet")

    doc.add_heading("六、说明", level=1)
    doc.add_paragraph("本报告由系统基于本地数据库实时统计生成，所有数字均直接取自查询结果，未经过人工修改或推测。")
    source_text = "大模型解析" if payload.get("source") == "llm" else "规则引擎解析"
    doc.add_paragraph(f"数据来源：{payload.get('meta', {}).get('sheet_title') or '-'}；解析方式：{source_text}。")

    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
