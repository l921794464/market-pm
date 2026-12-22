import json
from datetime import datetime
from typing import Any, Dict, Optional

from .models import audit_logs


def _json(detail: Any) -> str:
    if detail is None:
        return ""
    if isinstance(detail, str):
        return detail
    return json.dumps(detail, ensure_ascii=False, default=str)


def record(db, user: Optional[dict], action: str, resource_type: str = "", resource_key: str = "",
           detail: Any = None, result: str = "success", request=None):
    ip = ""
    ua = ""
    if request is not None:
        ip = request.client.host if request.client else ""
        ua = request.headers.get("user-agent", "")[:500]
    db.execute(audit_logs.insert().values(
        user_id=user["id"] if user else None,
        username=user["username"] if user else "system",
        action=action,
        resource_type=resource_type,
        resource_key=str(resource_key)[:500] if resource_key else "",
        result=result,
        detail=_json(detail),
        ip=ip,
        user_agent=ua,
        created_at=datetime.now().isoformat(timespec="seconds"),
    ))


def diff_values(old: Dict[str, Any], new: Dict[str, Any], labels: Dict[str, str]) -> Dict[str, Any]:
    changes = {}
    for field, new_val in new.items():
        old_val = old.get(field)
        if (old_val or "") == (new_val or ""):
            continue
        changes[field] = {
            "label": labels.get(field, field),
            "old": old_val,
            "new": new_val,
        }
    return changes
