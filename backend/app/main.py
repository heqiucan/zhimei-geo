"""FastAPI application assembly (public shared entry)."""
from __future__ import annotations

from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.core.config import REPO_ROOT, get_settings, validate_jwt_secret
from backend.app.core.database import configure_database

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
    configure_database(database_url or settings.database_url)
    monitor_runtime = MonitorRuntime(scheduler_enabled=enable_scheduler)
    set_monitor_runtime(monitor_runtime)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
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
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/health", tags=["system"])
    def health() -> dict:
        return {
            "service": "zhimei-geo",
            "status": "ok",
            "stage": "modules-1-6",
            "auth_provider": settings.auth_provider,
            "share_preview": settings.app_env == "share_preview",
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
