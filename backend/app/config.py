import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
TEMPLATE_DIR = BASE_DIR / "templates"
SOURCE_TEMPLATE = TEMPLATE_DIR / "source_original.xlsx"
EXPORT_TEMPLATE = TEMPLATE_DIR / "export_template.xlsx"
DB_PATH = DATA_DIR / "app.db"
BACKUP_DIR = DATA_DIR / "backups"
IMPORT_DIR = DATA_DIR / "imports"
LOG_DIR = DATA_DIR / "logs"
META_CACHE = DATA_DIR / "meta_cache.json"

for d in (DATA_DIR, TEMPLATE_DIR, BACKUP_DIR, IMPORT_DIR, LOG_DIR):
    d.mkdir(parents=True, exist_ok=True)

HOST = os.environ.get("MPS_HOST", "0.0.0.0")
PORT = int(os.environ.get("MPS_PORT", "8000"))
SESSION_HOURS = 12
MAX_IMPORT_MB = 50

DEFAULT_UNC_ROOT = r"\\User-20200904ic\1、市场部共享\2、项目资料"

DEFAULT_SETTINGS = {
    "system_name": "市场部项目信息管理系统",
    "unc_root": DEFAULT_UNC_ROOT,
    "allowed_roots": DEFAULT_UNC_ROOT,
    "backup_enabled": "1",
    "backup_time": "02:30",
    "retention_days": "30",
    "max_backups": "100",
    "backup_dir": str(BACKUP_DIR),
    "assistant_vbs_path": r"\\User-20200904ic\1、市场部共享\2、项目资料\_tools\open_folder.vbs",
    # 钉钉宜搭对接（只读拉取，用于与本地台账交叉比对）
    "yida_app_key": "",
    "yida_app_secret": "",
    "yida_app_type": "",
    "yida_system_token": "",
    "yida_user_id": "",
    "yida_corp_id": "",
    # 本地离线大模型（Ollama），用于自然语言数据检索
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_model": "deepseek-r1:14b",
}

ROLE_PERMISSIONS = {
    "admin": {
        "view", "create", "update", "delete", "import", "export",
        "open_folder", "view_audit", "manage_users", "manage_settings", "manage_backups",
    },
    "user": {
        "view", "create", "update", "delete", "import", "export",
        "open_folder", "view_audit",
    },
}


def has_perm(role: str, perm: str) -> bool:
    return perm in ROLE_PERMISSIONS.get(role, set())
