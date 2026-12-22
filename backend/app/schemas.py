from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str
    password: str


class ChangePasswordIn(BaseModel):
    old_password: str
    new_password: str


class FilterIn(BaseModel):
    key: str
    op: str = "eq"
    value: Any = None


class QueryIn(BaseModel):
    page: int = 1
    page_size: int = 100
    fields: Optional[List[str]] = None
    sort: Optional[str] = None
    order: str = "asc"
    filters: List[FilterIn] = Field(default_factory=list)
    keyword: Optional[str] = None


class StatsGroupIn(BaseModel):
    sheet: str
    group_by: List[str]
    metrics: List[str] = Field(default_factory=list)
    filters: List[FilterIn] = Field(default_factory=list)
    top_n: Optional[int] = None


class StatsSummaryIn(BaseModel):
    sheet: str = "projects"
    filters: List[FilterIn] = Field(default_factory=list)
    top_n: int = 10


class StatsDistributionIn(BaseModel):
    sheet: str
    column: str
    metric: Optional[str] = None
    filters: List[FilterIn] = Field(default_factory=list)
    top_n: Optional[int] = None


class ImportExecuteIn(BaseModel):
    job_id: str
    mode: str = "merge"
    conflict: str = "overwrite"


class UserCreateIn(BaseModel):
    username: str
    display_name: str
    password: str
    role: str = "user"


class UserUpdateIn(BaseModel):
    display_name: Optional[str] = None
    role: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None


class SettingsIn(BaseModel):
    values: Dict[str, str]


class RestoreIn(BaseModel):
    password: str


class FolderOpenIn(BaseModel):
    path: Optional[str] = None


class YidaConfigIn(BaseModel):
    app_key: Optional[str] = None
    app_secret: Optional[str] = None
    app_type: Optional[str] = None
    system_token: Optional[str] = None
    user_id: Optional[str] = None
    corp_id: Optional[str] = None


class YidaCompareIn(BaseModel):
    set_key: str


class AssistantAskIn(BaseModel):
    question: str
    use_llm: bool = True
    narrate: bool = False
    history: Optional[List[Dict[str, str]]] = None
    prev_plan: Optional[Dict[str, Any]] = None


class AssistantChatStreamIn(BaseModel):
    question: str
    history: Optional[List[Dict[str, str]]] = None


class AssistantReportIn(BaseModel):
    question: str
    use_llm: bool = True
    narrate: bool = True


class AuditQueryIn(BaseModel):
    page: int = 1
    page_size: int = 50
    username: Optional[str] = None
    action: Optional[str] = None
    resource_type: Optional[str] = None
    result: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    keyword: Optional[str] = None
