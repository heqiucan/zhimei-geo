"""FastAPI application assembly (public shared entry)."""
from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path

from sqlalchemy.exc import DataError
from fastapi.responses import JSONResponse
from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.core.bootstrap import initialize_runtime_database
from backend.app.core.config import REPO_ROOT, get_settings, validate_jwt_secret
from backend.app.core.database import configure_database
from backend.app.core.hardening import HSTS, SECURITY_HEADERS, is_production, validate_production_settings

logger = logging.getLogger(__name__)
from backend.app.modules.auth.router import router as auth_router
from backend.app.modules.geo_monitor.router import router as geo_monitor_router
from backend.app.modules.geo_monitor.scheduler import MonitorRuntime, set_monitor_runtime
from backend.app.modules.geo_projects.router import router as geo_projects_router
from backend.app.modules.geo_reports.router import router as geo_reports_router
from backend.app.modules.geo_workflow.router import router as geo_workflow_router
from backend.app.modules.knowledge.router import router as knowledge_router


def create_app(
    *,
    database_url: str | None = None,
    frontend_dist: Path | None = None,
    enable_scheduler: bool | None = None,
) -> FastAPI:
    settings = get_settings()
    validate_jwt_secret(settings)
    validate_production_settings(settings)
    production = is_production(settings)
    explicit_db = database_url is not None
    runtime_db_state: dict[str, str | None] = {
        "db_mode": "sqlite" if (database_url or settings.database_url).startswith("sqlite") else "postgresql",
        "db_fallback_reason": None,
    }
    if explicit_db:
        configure_database(database_url)
    monitor_runtime = MonitorRuntime(scheduler_enabled=enable_scheduler)
    set_monitor_runtime(monitor_runtime)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        if not explicit_db:
            mode, reason = initialize_runtime_database(get_settings())
            runtime_db_state["db_mode"] = mode
            runtime_db_state["db_fallback_reason"] = reason
        set_monitor_runtime(monitor_runtime)
        application.state.monitor_runtime = monitor_runtime
        await monitor_runtime.start()
        try:
            yield
        finally:
            await monitor_runtime.stop()

    app = FastAPI(
        title="智媒 GEO · 医美企业版 API",
        version="0.1.0",
        description="国内大型医美集团 AI 搜索可见性监测与事实驱动合规内容优化平台（可插拔 GEO 模块）",
        lifespan=lifespan,
        # The interactive API docs list every endpoint; do not publish them on the internet.
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )

    @app.middleware("http")
    async def _security_headers(request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if production:
            response.headers.setdefault("Strict-Transport-Security", HSTS)
        return response

    @app.exception_handler(DataError)
    async def _data_error_handler(request, exc: DataError):  # noqa: ARG001
        # Values the database cannot store (NUL bytes, out-of-range numbers/dates) are bad
        # input, not a server fault.
        return JSONResponse(status_code=422, content={"detail": "提交的内容包含无法保存的字符或超出范围的数值。"})

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", tags=["system"])
    def health() -> dict:
        current_settings = get_settings()
        return {
            "service": "zhimei-geo",
            "status": "ok",
            "stage": "modules-1-6",
            "auth_provider": current_settings.auth_provider,
            "share_preview": current_settings.app_env == "share_preview",
            "dev_auto_login": current_settings.app_env == "development" and current_settings.dev_auto_login,
            "db_mode": runtime_db_state["db_mode"],
            "db_fallback_reason": runtime_db_state["db_fallback_reason"],
        }

    app.include_router(auth_router)
    app.include_router(geo_projects_router)
    app.include_router(knowledge_router)
    app.include_router(geo_monitor_router)
    app.include_router(geo_workflow_router)
    app.include_router(geo_reports_router)

    dist_dir = frontend_dist or (REPO_ROOT / "frontend" / "dist")
    if dist_dir.exists():
        dist_root = dist_dir.resolve()
        assets_dir = dist_root / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            normalized = full_path.lstrip("/")
            if normalized == "api" or normalized.startswith("api/"):
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
            if normalized:
                if ".." in Path(normalized).parts or "\\" in normalized:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
                try:
                    resolved = (dist_root / normalized).resolve()
                except OSError as exc:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found") from exc
                if not resolved.is_relative_to(dist_root):
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")
                if resolved.is_file():
                    return FileResponse(str(resolved))
            return FileResponse(str(dist_root / "index.html"))

    return app


app = create_app()
