"""钉钉宜搭数据读取与交叉比对。

原则：
- 只读宜搭（仅调用查询接口，不做任何写入/修改）；
- 只读本地数据库（SELECT），不产生任何数据变更；
- 全部结果仅在内存中计算，不落盘、不外传。
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import requests

from .config import DATA_DIR
from .models import business_tables

BASE_URL = "https://api.dingtalk.com"
SCHEMA_PATH = DATA_DIR / "yida_form_schemas.json"
TIMEOUT = 20

_token_cache: Dict[str, Any] = {"app_key": "", "token": "", "expires_at": 0.0}

CRED_KEYS = ("app_key", "app_secret", "app_type", "system_token", "user_id", "corp_id")


class YidaError(RuntimeError):
    """宜搭接口调用异常。"""


# ---------------------------------------------------------------- 基础工具
def credentials(settings: Dict[str, str]) -> Dict[str, str]:
    return {k: (settings.get(f"yida_{k}") or "").strip() for k in CRED_KEYS}


def is_configured(creds: Dict[str, str]) -> bool:
    return all(creds.get(k) for k in ("app_key", "app_secret", "app_type", "system_token", "user_id"))


def load_schemas() -> Dict[str, Any]:
    if not SCHEMA_PATH.exists():
        return {}
    try:
        return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def access_token(creds: Dict[str, str]) -> str:
    now = time.time()
    if (_token_cache["token"] and _token_cache["app_key"] == creds["app_key"]
            and _token_cache["expires_at"] > now + 60):
        return _token_cache["token"]
    try:
        resp = requests.post(
            f"{BASE_URL}/v1.0/oauth2/accessToken",
            json={"appKey": creds["app_key"], "appSecret": creds["app_secret"]},
            timeout=TIMEOUT,
        )
        data = resp.json()
    except Exception as exc:  # 网络异常
        raise YidaError(f"无法连接钉钉开放平台：{exc}") from exc
    token = data.get("accessToken")
    if not token:
        raise YidaError(f"获取 access_token 失败：{data.get('message') or resp.status_code}")
    _token_cache.update(
        app_key=creds["app_key"], token=token,
        expires_at=now + int(data.get("expireIn") or 7200),
    )
    return token


def _fmt_value(component: Dict[str, Any]) -> Any:
    """把宜搭组件的 fieldData 转成可读值。"""
    field_data = component.get("fieldData") or {}
    value = field_data.get("value")
    name = component.get("componentName")

    if name == "DateField" and isinstance(value, (int, float)) and value:
        try:
            return datetime.fromtimestamp(value / 1000).strftime("%Y-%m-%d")
        except (ValueError, OSError):
            return str(value)
    if isinstance(value, list):
        labels = []
        for item in value:
            if isinstance(item, dict):
                label = item.get("label") or item.get("name") or item.get("key") or ""
            else:
                label = item
            label = str(label).strip()
            if label:
                labels.append(label)
        return "、".join(labels)
    if isinstance(value, dict):
        return str(value.get("label") or value.get("text") or value.get("value") or "")
    if value is None:
        return ""
    return value


def parse_instance(item: Dict[str, Any]) -> Dict[str, Any]:
    """把一条表单实例解析为 {字段ID: 值} + 元信息。"""
    try:
        components = json.loads(item.get("instanceValue") or "[]")
    except Exception:
        components = []
    values: Dict[str, Any] = {}
    for comp in components:
        field_id = comp.get("fieldId")
        if field_id:
            values[field_id] = _fmt_value(comp)
    originator = ((item.get("originator") or {}).get("userName") or {})
    return {
        "instance_id": item.get("formInstanceId"),
        "title": item.get("title") or "",
        "created": item.get("createdTimeGMT") or "",
        "modified": item.get("modifiedTimeGMT") or "",
        "creator": originator.get("nameInChinese") or "",
        "values": values,
    }


def list_instances(creds: Dict[str, str], form_uuid: str,
                   page_size: int = 100, max_instances: int = 3000) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """分页拉取表单实例（只读）。返回 (实例列表, 元信息)。"""
    token = access_token(creds)
    rows: List[Dict[str, Any]] = []
    total = None
    page = 1
    truncated = False
    while True:
        payload = {
            "appType": creds["app_type"],
            "systemToken": creds["system_token"],
            "userId": creds["user_id"],
            "language": "zh_CN",
            "formUuid": form_uuid,
            "currentPage": page,
            "pageSize": page_size,
        }
        try:
            resp = requests.post(
                f"{BASE_URL}/v2.0/yida/forms/instances/search",
                headers={"x-acs-dingtalk-access-token": token},
                json=payload, timeout=TIMEOUT,
            )
            data = resp.json()
        except Exception as exc:
            raise YidaError(f"读取宜搭表单数据失败：{exc}") from exc
        if resp.status_code != 200:
            raise YidaError(f"宜搭接口返回 {resp.status_code}：{data.get('message') or data}")
        total = data.get("totalCount", total)
        batch = data.get("data") or []
        rows.extend(batch)
        if not batch or (total is not None and len(rows) >= int(total)):
            break
        if len(rows) >= max_instances:
            truncated = True
            break
        page += 1
        if page > 200:
            truncated = True
            break
    meta = {
        "total_reported": int(total) if total is not None else None,
        "fetched": len(rows),
        "truncated": truncated,
    }
    return rows, meta


# ---------------------------------------------------------------- 归一化
def norm_key(value: Any) -> str:
    """项目编号归一化：优先取 8 位以上数字串的末 8 位，否则去空白转大写。"""
    text = str(value or "").strip()
    if not text:
        return ""
    numbers = re.findall(r"\d{8,}", text)
    if numbers:
        return numbers[-1][-8:]
    return re.sub(r"\s+", "", text).upper()


def to_number(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).replace(",", "").replace("￥", "").replace("¥", "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def norm_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


# ---------------------------------------------------------------- 比对配置
COMPARE_SETS: List[Dict[str, Any]] = [
    {
        "key": "projects_inherit",
        "title": "承接项目登记 ↔ 项目统计总表",
        "form_name": "承接项目登记",
        "form_uuid": "FORM-456311C1F55042E7BA84AC47637C319DQT4E",
        "sheet": "projects",
        "mode": "field",
        "key_yida": "textField_mbiqbtip",
        "key_local": "c_a",
        "name_yida": "textField_mbiqbtir",
        "name_local": "c_d",
        "fields": [
            {"label": "项目名称", "yida": "textField_mbiqbtir", "local": "c_d", "type": "text"},
            {"label": "合同额", "yida": "numberField_mbj5cqup", "local": "c_k", "type": "number"},
            {"label": "总开票金额", "yida": "numberField_mbj012ms", "local": "c_n", "type": "number"},
            {"label": "总回款金额", "yida": "numberField_mbj012mu", "local": "c_o", "type": "number"},
            {"label": "总尾款金额", "yida": "numberField_mbj5cqur", "local": "c_p", "type": "number"},
            {"label": "市场部产值", "yida": "numberField_mbogdtbg", "local": "c_u", "type": "number"},
            {"label": "合同状态", "yida": "selectField_mbj012mw", "local": "c_f", "type": "text"},
            {"label": "发包单位", "yida": "selectField_mbiqbtix", "local": "c_e", "type": "text"},
        ],
    },
    {
        "key": "projects_invoice",
        "title": "开票登记（按项目汇总） ↔ 项目统计总表·总开票金额",
        "form_name": "开票登记",
        "form_uuid": "FORM-CD659B607CFE4FADAB6A93385B147CEFKHER",
        "sheet": "projects",
        "mode": "aggregate",
        "group_yida": "selectField_mbkg8v07",
        "amount_yida": "numberField_mbkg8v09",
        "date_yida": "dateField_mbkg8v0d",
        "key_local": "c_a",
        "name_local": "c_d",
        "total_local": "c_n",
        "amount_label": "开票金额合计",
    },
    {
        "key": "projects_payment",
        "title": "回款登记（按项目汇总） ↔ 项目统计总表·项目总回款",
        "form_name": "回款登记",
        "form_uuid": "FORM-0EAE488087ED4A5292519B9A4AE06480HNC3",
        "sheet": "projects",
        "mode": "aggregate",
        "group_yida": "selectField_mbkic7u1",
        "amount_yida": "numberField_mbkic7u6",
        "date_yida": "dateField_mbkic7u8",
        "key_local": "c_a",
        "name_local": "c_d",
        "total_local": "c_o",
        "amount_label": "回款金额合计",
    },
    {
        "key": "fb_purchase",
        "title": "采购项目登记 ↔ FB-技术服务统计",
        "form_name": "采购项目登记",
        "form_uuid": "FORM-E578A08F168343CBB4040B784CCB9AC08D7P",
        "sheet": "fb",
        "mode": "field",
        "key_yida": "textField_mbt5ukhf",
        "key_local": "c_a",
        "name_yida": "textField_mc4gy9d6",
        "name_local": "c_c",
        "fields": [
            {"label": "项目名称", "yida": "textField_mc4gy9d6", "local": "c_c", "type": "text"},
            {"label": "合同额", "yida": "numberField_mbt5ukhz", "local": "c_i", "type": "number"},
            {"label": "总收票金额", "yida": "numberField_mbt5uki1", "local": "c_j", "type": "number"},
            {"label": "总付款金额", "yida": "numberField_mbt5uki3", "local": "c_k", "type": "number"},
            {"label": "尾款金额", "yida": "numberField_mbt5uki7", "local": "c_m", "type": "number"},
        ],
    },
]

SET_BY_KEY = {item["key"]: item for item in COMPARE_SETS}

MAX_DIFF_ROWS = 500


def set_catalog() -> List[Dict[str, Any]]:
    schemas = load_schemas()
    out = []
    for item in COMPARE_SETS:
        entry = {
            "key": item["key"],
            "title": item["title"],
            "form_name": item["form_name"],
            "form_uuid": item["form_uuid"],
            "sheet": item["sheet"],
            "mode": item["mode"],
            "mappings": [],
        }
        if item["mode"] == "field":
            entry["mappings"] = [
                {"label": f["label"], "yida_field": f["yida"], "local_field": f["local"]}
                for f in item["fields"]
            ]
        else:
            entry["mappings"] = [
                {"label": item.get("amount_label", "金额合计"), "yida_field": item["amount_yida"],
                 "local_field": item["total_local"]},
            ]
        schema = schemas.get(item["form_name"]) or {}
        entry["yida_fields"] = len(schema.get("components") or [])
        out.append(entry)
    return out


# ---------------------------------------------------------------- 本地数据
def _local_rows(sheet: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    table = business_tables()[sheet]
    columns = {col.name for col in table.columns}
    from .db import get_session  # noqa: F401  (仅用于类型提示，不创建会话)
    from . import db as dbmod
    if dbmod.SessionLocal is None:
        raise YidaError("数据库未初始化")
    session = dbmod.SessionLocal()
    try:
        rows = [dict(row) for row in session.execute(table.select()).mappings()]
    finally:
        session.close()
    latest = ""
    if "updated_at" in columns:
        values = [r.get("updated_at") for r in rows if r.get("updated_at")]
        latest = max(values) if values else ""
    meta = {"total_rows": len(rows), "latest_updated": latest}
    return rows, meta


# ---------------------------------------------------------------- 比对引擎
def run_compare(set_key: str, max_instances: int = 3000) -> Dict[str, Any]:
    cfg = SET_BY_KEY.get(set_key)
    if not cfg:
        raise YidaError(f"未知的比对方案：{set_key}")

    from .models import get_settings
    from . import db as dbmod
    if dbmod.SessionLocal is None:
        raise YidaError("数据库未初始化")
    session = dbmod.SessionLocal()
    try:
        settings = get_settings(session)
    finally:
        session.close()

    creds = credentials(settings)
    if not is_configured(creds):
        raise YidaError("宜搭凭据未配置，请先在本页面填写并保存")

    started = time.time()
    raw_instances, yida_meta = list_instances(creds, cfg["form_uuid"], max_instances=max_instances)
    instances = [parse_instance(item) for item in raw_instances]
    local_rows, local_meta = _local_rows(cfg["sheet"])

    if cfg["mode"] == "field":
        result = _compare_field(cfg, instances, local_rows)
    else:
        result = _compare_aggregate(cfg, instances, local_rows)

    latest_yida = max((inst["modified"] for inst in instances if inst.get("modified")), default="")
    result.update({
        "set_key": set_key,
        "title": cfg["title"],
        "form_name": cfg["form_name"],
        "form_uuid": cfg["form_uuid"],
        "sheet": cfg["sheet"],
        "mode": cfg["mode"],
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "duration_ms": int((time.time() - started) * 1000),
        "yida": {
            "total_instances": yida_meta["fetched"],
            "reported_total": yida_meta["total_reported"],
            "truncated": yida_meta["truncated"],
            "latest_modified": latest_yida,
            "update_frequency": "实时（每次比对直连宜搭接口拉取，无本地缓存）",
        },
        "local": {
            "total_rows": local_meta["total_rows"],
            "latest_updated": local_meta["latest_updated"],
            "update_frequency": "实时（页面保存即写库）",
        },
    })
    return result


def _compare_field(cfg: Dict[str, Any], instances: List[Dict[str, Any]],
                   local_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    yida_map: Dict[str, Dict[str, Any]] = {}
    duplicates = 0
    for inst in instances:
        key = norm_key(inst["values"].get(cfg["key_yida"]))
        if not key:
            continue
        if key in yida_map:
            duplicates += 1
        yida_map[key] = inst

    local_map: Dict[str, Dict[str, Any]] = {}
    local_no_key = 0
    for row in local_rows:
        key = norm_key(row.get(cfg["key_local"]))
        if not key:
            local_no_key += 1
            continue
        local_map[key] = row

    only_yida: List[Dict[str, Any]] = []
    only_local: List[Dict[str, Any]] = []
    field_diffs: List[Dict[str, Any]] = []
    compared_cells = 0
    diff_cells = 0

    for key, inst in yida_map.items():
        row = local_map.get(key)
        if row is None:
            only_yida.append({
                "key": key,
                "name": str(inst["values"].get(cfg["name_yida"]) or inst.get("title") or ""),
                "source": "宜搭",
            })
            continue
        name = str(inst["values"].get(cfg["name_yida"]) or row.get(cfg["name_local"]) or "")
        for field in cfg["fields"]:
            compared_cells += 1
            yida_value = inst["values"].get(field["yida"])
            local_value = row.get(field["local"])
            if field["type"] == "number":
                left, right = to_number(yida_value), to_number(local_value)
                same = (left is None and right is None) or (
                    left is not None and right is not None and abs(left - right) < 0.01)
                if left is None and right in (None, 0):
                    same = True
                if right is None and left in (None, 0):
                    same = True
                delta = None if (left is None or right is None) else round(left - right, 2)
            else:
                same = norm_text(yida_value) == norm_text(local_value)
                delta = None
            if not same:
                diff_cells += 1
                if len(field_diffs) < MAX_DIFF_ROWS:
                    field_diffs.append({
                        "key": key, "name": name, "field": field["label"],
                        "yida_value": yida_value if yida_value not in (None, "") else "",
                        "local_value": local_value if local_value not in (None, "") else "",
                        "delta": delta,
                        "type": "数值差异" if field["type"] == "number" else "文本差异",
                    })

    for key, row in local_map.items():
        if key not in yida_map:
            only_local.append({
                "key": key,
                "name": str(row.get(cfg["name_local"]) or ""),
                "source": "本地",
            })

    matched = len(set(yida_map) & set(local_map))
    union = len(set(yida_map) | set(local_map)) or 1
    return {
        "summary": {
            "yida_keys": len(yida_map),
            "local_keys": len(local_map),
            "matched_keys": matched,
            "only_yida": len(only_yida),
            "only_local": len(only_local),
            "compared_cells": compared_cells,
            "diff_cells": diff_cells,
            "duplicate_yida": duplicates,
            "local_without_key": local_no_key,
            "consistency": round((compared_cells - diff_cells) / compared_cells * 100, 2) if compared_cells else None,
            "completeness": round(matched / union * 100, 2),
        },
        "only_yida": only_yida[:MAX_DIFF_ROWS],
        "only_local": only_local[:MAX_DIFF_ROWS],
        "field_diffs": field_diffs,
    }


def _compare_aggregate(cfg: Dict[str, Any], instances: List[Dict[str, Any]],
                       local_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    yida_sum: Dict[str, float] = {}
    yida_count: Dict[str, int] = {}
    yida_name: Dict[str, str] = {}
    for inst in instances:
        group_value = inst["values"].get(cfg["group_yida"])
        key = norm_key(group_value)
        if not key:
            continue
        amount = to_number(inst["values"].get(cfg["amount_yida"])) or 0.0
        yida_sum[key] = round(yida_sum.get(key, 0.0) + amount, 2)
        yida_count[key] = yida_count.get(key, 0) + 1
        if key not in yida_name:
            yida_name[key] = str(group_value or "")

    local_map: Dict[str, Dict[str, Any]] = {}
    for row in local_rows:
        key = norm_key(row.get(cfg["key_local"]))
        if not key:
            continue
        local_map[key] = row

    only_yida: List[Dict[str, Any]] = []
    only_local: List[Dict[str, Any]] = []
    field_diffs: List[Dict[str, Any]] = []
    matched = 0
    diff_cells = 0

    for key, total in yida_sum.items():
        row = local_map.get(key)
        if row is None:
            only_yida.append({
                "key": key, "name": yida_name.get(key, ""),
                "source": "宜搭",
                "detail": f"{yida_count.get(key, 0)} 笔，合计 {total}",
            })
            continue
        matched += 1
        local_total = to_number(row.get(cfg["total_local"]))
        local_amount = local_total or 0.0
        if abs(local_amount - total) >= 0.01:
            diff_cells += 1
            if len(field_diffs) < MAX_DIFF_ROWS:
                field_diffs.append({
                    "key": key,
                    "name": str(row.get(cfg["name_local"]) or yida_name.get(key, "")),
                    "field": cfg.get("amount_label", "金额合计"),
                    "yida_value": total,
                    "local_value": local_total if local_total is not None else "",
                    "delta": round(total - local_amount, 2),
                    "type": "汇总金额差异",
                    "detail": f"宜搭 {yida_count.get(key, 0)} 笔明细",
                })

    for key, row in local_map.items():
        if key not in yida_sum:
            only_local.append({
                "key": key,
                "name": str(row.get(cfg["name_local"]) or ""),
                "source": "本地",
                "detail": f"本地合计 {to_number(row.get(cfg['total_local'])) or 0}",
            })

    union = len(set(yida_sum) | set(local_map)) or 1
    return {
        "summary": {
            "yida_keys": len(yida_sum),
            "local_keys": len(local_map),
            "matched_keys": matched,
            "only_yida": len(only_yida),
            "only_local": len(only_local),
            "compared_cells": matched,
            "diff_cells": diff_cells,
            "duplicate_yida": 0,
            "local_without_key": 0,
            "consistency": round((matched - diff_cells) / matched * 100, 2) if matched else None,
            "completeness": round(matched / union * 100, 2),
        },
        "only_yida": only_yida[:MAX_DIFF_ROWS],
        "only_local": only_local[:MAX_DIFF_ROWS],
        "field_diffs": field_diffs,
    }


def test_connection() -> Dict[str, Any]:
    """连通性测试：取 token 并拉 1 条记录，不写入任何数据。"""
    from .models import get_settings
    from . import db as dbmod
    if dbmod.SessionLocal is None:
        raise YidaError("数据库未初始化")
    session = dbmod.SessionLocal()
    try:
        settings = get_settings(session)
    finally:
        session.close()
    creds = credentials(settings)
    if not is_configured(creds):
        raise YidaError("宜搭凭据未配置")
    token = access_token(creds)
    rows, meta = list_instances(creds, COMPARE_SETS[0]["form_uuid"], page_size=1, max_instances=1)
    return {
        "ok": True,
        "token_prefix": token[:8] + "***",
        "form": COMPARE_SETS[0]["form_name"],
        "reported_total": meta.get("total_reported"),
        "sample_title": (parse_instance(rows[0])["title"] if rows else ""),
    }
