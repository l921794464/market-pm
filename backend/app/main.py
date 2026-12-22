import sys
from pathlib import Path
from urllib.parse import urlsplit

import mimetypes

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# 部分 Windows 环境的注册表把 .js 关联成 text/plain，导致浏览器拒绝执行 ES 模块（页面白屏）。
# 这里强制覆盖前端静态资源的 MIME 类型。
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")

from . import db as dbmod
from .backups import cleanup, reschedule, shutdown
from .bootstrap import seed_admin
from .config import BASE_DIR
from .db import get_session, init_engine
from .models import create_schema
from .routers import admin, assistant, audit, auth, dashboard, excel, ledger, records, stats, users, yida
from .template_builder import ensure_export_template

DIST = BASE_DIR.parent / "frontend" / "dist"

app = FastAPI(title="市场部项目信息管理系统", version="1.0.0")
app.add_middleware(GZipMiddleware, minimum_size=1024)

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _same_host(a: str, b: str) -> bool:
    """比较两个 host[:port]，忽略端口与大小写，并视 localhost/127.0.0.1/[::1] 为同源。"""
    a = (a or "").strip().lower()
    b = (b or "").strip().lower()
    if not a or not b:
        return True
    ha = urlsplit(f"//{a}").hostname or ""
    hb = urlsplit(f"//{b}").hostname or ""
    if ha == hb:
        return True
    return ha in LOCAL_HOSTS and hb in LOCAL_HOSTS


@app.middleware("http")
async def security_middleware(request: Request, call_next):
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        if request.url.path.startswith("/api/") and request.headers.get("x-requested-with") != "XMLHttpRequest":
            return JSONResponse({"detail": "非法请求来源"}, status_code=400)
        origin = request.headers.get("origin")
        if origin:
            host = request.headers.get("host", "")
            if not _same_host(urlsplit(origin).netloc, host):
                return JSONResponse({"detail": "跨站请求已拒绝"}, status_code=403)
    return await call_next(request)


@app.on_event("startup")
def startup():
    init_engine()
    create_schema()
    db = dbmod.SessionLocal()
    try:
        seed_admin(db)
        settings = None
        from .models import get_settings
        settings = get_settings(db)
        if settings.get("backup_enabled") == "1":
            cleanup(db)
    except Exception:
        db.rollback()
    finally:
        db.close()
    ensure_export_template()
    reschedule()


@app.on_event("shutdown")
def shutdown_event():
    shutdown()


@app.get("/api/health")
def health():
    return {"ok": True, "service": "市场部项目信息管理系统"}


for r in (auth.router, users.router, records.router, stats.router, dashboard.router, excel.router, audit.router, admin.router, yida.router, assistant.router, ledger.router):
    app.include_router(r)

if DIST.exists():
    assets = DIST / "assets"
    if assets.exists():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        target = DIST / full_path
        if target.is_file():
            return FileResponse(target)
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache, must-revalidate"})
else:
    @app.get("/")
    def index_missing():
        return {"detail": "前端尚未构建，请先运行 setup.bat"}
