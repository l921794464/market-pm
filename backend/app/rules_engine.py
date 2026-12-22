# -*- coding: utf-8 -*-
"""
模式化问答规则引擎（Rule-Driven QA Engine）
================================================
基于数据库真实表结构 / 字段定义 / 数据分布 / 业务逻辑，构建一套确定性、
可执行、可扩展的规则体系。规则命中后直接生成标准查询计划（plan dict），
无需调用本地大模型，从而把高频业务问题的响应速度压到毫秒级、准确率拉到近 100%。

设计要点：
1. 表驱动：所有规则集中在 RULES 列表，新增场景只需追加一条规则。
2. 优先级：高优先级规则先匹配；同优先级按列表顺序。
3. 触发条件：关键词命中 + 排除词（DENY）过滤，支持精确/模糊/指代。
4. 输出标准 plan：字段与 _validate_plan / _execute 完全对齐，可直接消费。
5. 扩展接口：register_rule() 供外部动态注册；match() 返回 (plan, rule_id, took_ms)。

字段口径（projects 表，见 meta.py）：
  维度：c_l 承接年份 | c_f 合同状态 | c_bz 执行部门 | c_bw 所属行业
        c_bx 项目类型 | c_by 项目地点 | c_e 发包单位
  指标：c_k 合同额 | c_u 市场部产值 | c_n 总开票金额 | c_o 项目总回款
        c_p 总尾款金额 | c_r 开票未回款金额
  主键/名称：c_a 项目编号 | c_d 项目名称
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Dict, List, Optional, Tuple


# ---------------------------------------------------------------- 字段口径（集中维护）
# 指标关键词 → (字段, 自然语言标签)
METRIC_WORDS: List[Tuple[Tuple[str, ...], str, str]] = [
    (("合同额", "合同金额", "合同总值", "签合同"), "c_k", "合同额"),
    (("回款", "收款", "到账", "已收"), "c_o", "项目总回款"),
    (("开票", "发票", "开票额"), "c_n", "总开票金额"),
    (("尾款", "欠款", "未收尾款"), "c_p", "总尾款金额"),
    (("开票未回", "未回款", "未收账款", "挂账"), "c_r", "开票未回款金额"),
    (("产值",), "c_u", "市场部产值"),
]

# 维度关键词 → (字段, 标签)
DIM_WORDS: List[Tuple[Tuple[str, ...], str, str]] = [
    (("部门", "事业部", "分公司"), "c_bz", "执行部门"),
    (("项目类型", "类型", "工种"), "c_bx", "项目类型"),
    (("状态", "签订状态", "合同状态"), "c_f", "合同状态"),
    (("行业", "所属行业"), "c_bw", "所属行业"),
    (("地点", "地区", "省份", "城市"), "c_by", "项目地点"),
    (("发包单位", "甲方", "客户", "业主", "委托方"), "c_e", "发包单位"),
]

# 排序方向词
DESC_WORDS = ("最多", "最高", "最大", "最高额", "top", "前几名", "排行", "排名", "领先", "最多的")
ASC_WORDS = ("最少", "最低", "最小", "垫底")

# 追问/指代词（规则引擎在独立轮次可处理，多轮继承由上层负责）
FOLLOWUP_WORDS = ("那", "再", "这个", "它", "上面", "刚才", "其中", "换成", "只看", "呢", "拆开", "明细呢")


@dataclass
class Rule:
    """单条规则定义。

    所有触发均在“去空格小写后”的问句文本上做子串匹配（中文按原样）。
    match_func: 自定义判定（可选），命中返回 True。
    plan_func: (question, today) -> plan dict；静态字段时可省略，由模板直接生成。
    """
    rule_id: str
    priority: int                       # 数字越小优先级越高
    name: str                           # 场景名
    keywords: Tuple[str, ...] = ()      # 必须命中任一
    require_all: Tuple[str, ...] = ()   # 必须全部命中
    deny: Tuple[str, ...] = ()          # 命中任一则否决
    sheet: str = "projects"
    intent: str = "count"              # count / sum / group / list / rank
    metrics: List[str] = field(default_factory=list)
    group_by: List[str] = field(default_factory=list)
    agg: str = "sum"
    limit: int = 10
    sort_field: Optional[str] = None
    sort_order: str = "desc"
    answer_hint: str = ""               # 回答模板说明
    match_func: Optional[Callable[[str, date], bool]] = None
    plan_func: Optional[Callable[[str, date], Dict[str, Any]]] = None


# ---------------------------------------------------------------- 规则注册表
RULES: List[Rule] = []


def register_rule(rule: Rule) -> None:
    RULES.append(rule)
    RULES.sort(key=lambda r: r.priority)


def _has_any(text: str, words: Tuple[str, ...]) -> bool:
    return any(w in text for w in words)


def _detect_year(text: str, today: date) -> Optional[int]:
    m = re.search(r"(20\d{2})\s*年", text)
    if m:
        return int(m.group(1))
    if "去年" in text or "上年" in text:
        return today.year - 1
    if "今年" in text or "本年" in text or "本年度" in text:
        return today.year
    return None


def _detect_quarter(text: str) -> Optional[int]:
    qm = re.search(r"第?\s*([一二三四1-4])\s*季度", text)
    if qm:
        return {"一": 1, "二": 2, "三": 3, "四": 4}.get(qm.group(1)) or int(qm.group(1))
    return None


def _pick_metric(text: str, sheet: str = "projects") -> Optional[Tuple[str, str]]:
    """从问句抽取指标字段，返回 (field, label)。"""
    for words, field, label in METRIC_WORDS:
        if any(w in text for w in words):
            return field, label
    return None


def _pick_dim(text: str) -> Optional[Tuple[str, str]]:
    for words, field, label in DIM_WORDS:
        if any(w in text for w in words):
            return field, label
    return None


# ---------------------------------------------------------------- 核心：规则匹配
def match(question: str, today: Optional[date] = None
          ) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """对 question 做规则匹配。

    返回 (plan, rule_id, took_ms)。未命中返回 (None, None, took_ms)。
    plan 已补齐 time / limit / agg / sort 等字段，可直接交给 _validate_plan。
    """
    started = time.time()
    today = today or date.today()
    text = question.strip()
    if not text:
        return None, None, int((time.time() - started) * 1000)

    for rule in RULES:
        # 命中任一关键词
        if rule.keywords and not _has_any(text, rule.keywords):
            continue
        # 全部必须命中
        if rule.require_all and not all(w in text for w in rule.require_all):
            continue
        # 排除词
        if rule.deny and _has_any(text, rule.deny):
            continue
        # 自定义函数
        if rule.match_func and not rule.match_func(text, today):
            continue

        # 生成计划
        if rule.plan_func:
            plan = rule.plan_func(text, today)
        else:
            plan = _template_plan(rule, text, today)

        if plan:
            plan.setdefault("sheet", rule.sheet)
            plan.setdefault("intent", rule.intent)
            plan.setdefault("limit", rule.limit)
            plan.setdefault("agg", rule.agg)
            plan.setdefault("filters", [])
            year = _detect_year(text, today)
            quarter = _detect_quarter(text)
            plan["time"] = {"year": year, "quarter": quarter, "month": None}
            return plan, rule.rule_id, int((time.time() - started) * 1000)

    return None, None, int((time.time() - started) * 1000)


def _template_plan(rule: Rule, text: str, today: date) -> Dict[str, Any]:
    """按规则静态字段直接生成 plan。"""
    plan: Dict[str, Any] = {
        "sheet": rule.sheet,
        "intent": rule.intent,
        "metrics": list(rule.metrics),
        "group_by": list(rule.group_by),
        "filters": [],
        "limit": rule.limit,
        "agg": rule.agg,
        "time": {"year": _detect_year(text, today), "quarter": _detect_quarter(text), "month": None},
    }
    if rule.sort_field:
        plan["sort_field"] = rule.sort_field
        plan["sort_order"] = rule.sort_order
    return plan


# ---------------------------------------------------------------- 规则构建
# 关键修复：排名类（"X最多的项目"）按【项目名称 c_d】分组，而非项目类型 c_bx。
def _rank_project_plan(text: str, today: date) -> Dict[str, Any]:
    """「回款/合同额/开票/产值 最多的项目 / 前N名 / 排名」→ 按项目名称分组降序取Top。"""
    metric = _pick_metric(text)
    mfield = metric[0] if metric else "c_o"  # 默认回款
    # 识别 Top N
    m = re.search(r"前\s*(\d+)\s*名|top\s*(\d+)", text, flags=re.IGNORECASE)
    limit = int(m.group(1) or m.group(2)) if m else 10
    order = "asc" if _has_any(text, ASC_WORDS) else "desc"
    return {
        "sheet": "projects",
        "intent": "group",
        "metrics": [mfield],
        "group_by": ["c_d"],           # 项目名称——正确维度
        "filters": [],
        "limit": min(max(limit, 1), 50),
        "agg": "sum",
        "sort_field": mfield,
        "sort_order": order,
        "time": {"year": _detect_year(text, today), "quarter": _detect_quarter(text), "month": None},
    }


def _group_by_dim_plan(text: str, today: date) -> Dict[str, Any]:
    """「按部门/类型/行业/地点/单位 统计 合同额/开票/回款」→ 按维度分组，支持多指标。"""
    dim = _pick_dim(text)
    gfield = dim[0] if dim else "c_bz"
    # 多指标提取：识别所有命中的指标（"开票和回款"→ 两个都返回）
    picked_metrics: List[str] = []
    for words, field, label in METRIC_WORDS:
        if any(w in text for w in words) and field not in picked_metrics:
            picked_metrics.append(field)
    if not picked_metrics:
        picked_metrics = ["c_k"]  # 默认合同额
    return {
        "sheet": "projects",
        "intent": "group",
        "metrics": picked_metrics[:4],
        "group_by": [gfield],
        "filters": [],
        "limit": 20,
        "agg": "sum",
        "sort_field": picked_metrics[0],
        "sort_order": "desc",
        "time": {"year": _detect_year(text, today), "quarter": _detect_quarter(text), "month": None},
    }


def _scalar_sum_plan(text: str, today: date) -> Dict[str, Any]:
    """「今年合同额合计 / 回款总额」→ 标量求和。"""
    metric = _pick_metric(text)
    mfield = metric[0] if metric else "c_k"
    agg = "avg" if ("平均" in text or "均值" in text) else "sum"
    return {
        "sheet": "projects",
        "intent": "sum",
        "metrics": [mfield],
        "group_by": [],
        "filters": [],
        "limit": 1,
        "agg": agg,
        "time": {"year": _detect_year(text, today), "quarter": _detect_quarter(text), "month": None},
    }


def _count_plan(text: str, today: date) -> Dict[str, Any]:
    """「今年有多少个项目 / 几个项目 / 项目数」→ 计数。"""
    return {
        "sheet": "projects",
        "intent": "count",
        "metrics": [],
        "group_by": [],
        "filters": [],
        "limit": 1,
        "agg": "count",
        "time": {"year": _detect_year(text, today), "quarter": _detect_quarter(text), "month": None},
    }


def _list_project_plan(text: str, today: date) -> Dict[str, Any]:
    """「列出/有哪些/明细 今年的项目」→ 项目明细列表。"""
    return {
        "sheet": "projects",
        "intent": "list",
        "metrics": ["c_k", "c_o"],
        "group_by": [],
        "filters": [],
        "limit": 20,
        "agg": "sum",
        "time": {"year": _detect_year(text, today), "quarter": _detect_quarter(text), "month": None},
    }


# ---------------- 注册规则（优先级 10 最高，90 最低） ----------------
def _register_builtin() -> None:
    # R1: 项目级排名（最高优先级，避免被分组规则抢匹配）
    register_rule(Rule(
        rule_id="R1_RANK_PROJECT", priority=10, name="项目级金额排名",
        keywords=("最多的项目", "最多项目", "前几名", "前n名", "前", "排名", "排行", "top", "最高的项目", "最大的项目"),
        require_all=("项目",),
        deny=("按", "各部门", "各类型", "各行业", "对比", "比较"),
        match_func=lambda text, today: bool(
            _has_any(text, ("最多的项目", "最多项目", "排名", "排行", "top"))
            or re.search(r"前\s*\d+\s*名", text, flags=re.IGNORECASE)
            or re.search(r"top\s*\d+", text, flags=re.IGNORECASE)
        ),
        intent="group", limit=10,
        plan_func=_rank_project_plan,
        answer_hint="按项目名称分组，指标降序取 Top N",
    ))
    # R2: 带"项目"二字的最多/最高/最少/最低 → 也是项目排名
    register_rule(Rule(
        rule_id="R2_RANK_PROJECT2", priority=11, name="金额最高/最低的项目",
        keywords=("最多", "最高", "最少", "最低", "最大", "最小"),
        require_all=("项目",),
        deny=("按", "部门", "类型", "行业", "地点", "单位", "对比"),
        intent="group", limit=10,
        plan_func=_rank_project_plan,
    ))
    # R3: 维度分组统计
    register_rule(Rule(
        rule_id="R3_GROUP_DIM", priority=20, name="按维度分组统计",
        keywords=("按", "分别", "各部门", "各类型", "各行业", "各地点", "各单位", "分布", "构成", "占比"),
        require_all=(),
        deny=("最多的项目", "对比", "比较", "趋势"),
        intent="group", limit=20,
        plan_func=_group_by_dim_plan,
        answer_hint="按部门/类型/行业/地点/单位分组，指标求和降序",
    ))
    # R4: 标量求和
    register_rule(Rule(
        rule_id="R4_SCALAR_SUM", priority=30, name="金额合计/平均",
        keywords=("合计", "总额", "总共", "总和", "平均", "总额是多少"),
        require_all=(),
        deny=("按", "分别", "排名", "最多的项目", "列出", "明细"),
        intent="sum", limit=1,
        plan_func=_scalar_sum_plan,
    ))
    # R5: 计数
    register_rule(Rule(
        rule_id="R5_COUNT", priority=40, name="项目数量统计",
        keywords=("多少个", "几个", "项目数", "多少条", "多少笔", "数量"),
        require_all=(),
        deny=("合同额", "金额", "总额", "合计", "平均", "按"),
        intent="count", limit=1,
        plan_func=_count_plan,
    ))
    # R6: 项目明细列表
    register_rule(Rule(
        rule_id="R6_LIST", priority=50, name="项目明细列表",
        keywords=("列出", "有哪些", "明细", "列一下", "都有哪些"),
        require_all=(),
        deny=("按", "排名", "最多"),
        intent="list", limit=20,
        plan_func=_list_project_plan,
    ))


_register_builtin()


# ============================================================================
# 通用动态字段解析器（Dynamic Field Parser）
# ----------------------------------------------------------------------------
# 设计目标：不局限于硬编码的固定字段集合，而是基于真实表结构（dimensions /
# metrics）动态构建「中文标签 → 字段代码」映射，支持任意字段的自由组合：
#   - 任意数量指标（"开票和回款和产值" → 3 个指标全提取）
#   - 任意数量维度作为分组或条件线索
#   - 任意数量时间条件
#   - 实体值筛选由调用方（ask）接入 _resolve_entities 补充
# 字段映射规则：以 label 为关键词，按"长词优先"匹配，避免"开票"抢先命中"开票未回款"。
# ============================================================================

def dynamic_parse(question: str, today: date,
                  dims: List[Dict[str, str]],
                  metrics: List[Dict[str, str]]) -> Optional[Dict[str, Any]]:
    """基于真实表结构的通用问句解析。

    dims / metrics 形如 [{"field": "c_k", "label": "合同额"}, ...]
    返回标准 plan（含 metrics 列表、group_by、time）；无法确定意图返回 None。
    """
    text = question.strip()
    if not text:
        return None

    # ---- 1) 动态构建 指标标签→字段 与 维度标签→字段 映射（按标签长度降序，长词优先）----
    metric_entries = sorted(
        [(m["label"], m["field"]) for m in metrics],
        key=lambda x: len(x[0]), reverse=True,
    )
    dim_entries = sorted(
        [(d["label"], d["field"]) for d in dims],
        key=lambda x: len(x[0]), reverse=True,
    )

    # 指标字段代号集合（用于简称映射的合法性校验）
    valid_metric_fields = {m["field"] for m in metrics}

    # ---- 2) 多指标提取（简称优先）：所有命中的指标全部保留 ----
    # 问句多用简称（"开票/回款"），表定义是全称（"总开票金额"），
    # 因此先用简称映射表（METRIC_WORDS）匹配，再补全称 label 匹配。
    picked_metrics: List[str] = []
    for words, field, label in METRIC_WORDS:
        if field in valid_metric_fields and any(w in text for w in words):
            if field not in picked_metrics:
                picked_metrics.append(field)
    for label, field in metric_entries:
        if label and label in text and field not in picked_metrics:
            picked_metrics.append(field)

    # ---- 3) 维度提取：命中的维度作为分组线索 ----
    picked_dims: List[str] = []
    dim_labels_hit: List[str] = []
    for label, field in dim_entries:
        if label and label in text and field not in picked_dims:
            picked_dims.append(field)
            dim_labels_hit.append(label)

    # ---- 4) 时间提取 ----
    year = _detect_year(text, today)
    quarter = _detect_quarter(text)

    # ---- 5) 意图判定 ----
    # 核心原则：只要指标命中（"开票/回款/合同额"等），就是在问金额数值，
    # 即使句子里有"多少"也应按指标统计（"有多少开票"=问开票金额，不是问项目数）。
    count_ask = _has_any(text, ("多少个", "几个", "项目数", "多少条", "多少笔"))
    has_rank = _has_any(text, ("最多", "最高", "最少", "最低", "排名", "排行", "top"))
    has_group = _has_any(text, ("按", "分别", "各", "分布", "构成", "占比"))
    has_list = _has_any(text, ("列出", "有哪些", "明细", "列一下"))
    has_avg = "平均" in text or "均值" in text

    if has_rank and "项目" in text:
        return None  # 项目级排名由 R1/R2 接管
    if has_group and picked_dims:
        intent = "group"
        group_by = [picked_dims[0]]
        metrics_out = picked_metrics[:3] if picked_metrics else []
        agg = "avg" if has_avg else "sum"
    elif has_list:
        intent = "list"
        group_by = []
        metrics_out = picked_metrics[:3] if picked_metrics else ["c_k", "c_o"]
        agg = "sum"
    elif picked_metrics:
        # 多指标标量统计（"有多少开票、有多少回款" → 两个金额都返回）
        intent = "sum"
        group_by = []
        metrics_out = picked_metrics[:4]
        agg = "avg" if has_avg else "sum"
    elif count_ask:
        intent = "count"
        group_by = []
        metrics_out = []
        agg = "count"
    else:
        return None

    return {
        "sheet": "projects",
        "intent": intent,
        "metrics": metrics_out,
        "group_by": group_by,
        "filters": [],
        "limit": 20 if intent == "group" else (20 if intent == "list" else 1),
        "agg": agg,
        "time": {"year": year, "quarter": quarter, "month": None},
        "_picked_metric_labels": [l for l, f in metric_entries if f in picked_metrics],
        "_picked_dim_labels": dim_labels_hit,
    }


# ============================================================================
if __name__ == "__main__":
    # 自测
    import json
    for q in [
        "今年回款最多的项目",
        "今年合同额合计是多少",
        "今年有多少个项目",
        "按执行部门统计合同额",
        "列出今年的项目",
        "2025年回款前5名的项目",
    ]:
        plan, rid, ms = match(q)
        print(f"Q: {q}\n  rule={rid} ({ms}ms) plan={json.dumps(plan, ensure_ascii=False)}\n")
