"""FastAPI application assembly (public shared entry)."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.core.bootstrap import initialize_runtime_database
from backend.app.core.config import REPO_ROOT, get_settings
from backend.app.core.database import configure_database
from backend.app.modules.auth.router import router as auth_router
from backend.app.modules.geo_monitor.router import router as geo_monitor_router
from backend.app.modules.geo_projects.router import router as geo_projects_router
from backend.app.modules.geo_reports.router import router as geo_reports_router
from backend.app.modules.geo_workflow.router import router as geo_workflow_router
from backend.app.modules.knowledge.router import router as knowledge_router


def create_app(*, database_url: str | None = None, frontend_dist: Path | None = None) -> FastAPI:
    settings = get_settings()
    explicit_db = database_url is not None
    runtime_db_state: dict[str, str | None] = {
        "db_mode": "sqlite" if (database_url or settings.database_url).startswith("sqlite") else "postgresql",
        "db_fallback_reason": None,
    }
    if explicit_db:
        configure_database(database_url)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if not explicit_db:
            mode, reason = initialize_runtime_database(get_settings())
            runtime_db_state["db_mode"] = mode
            runtime_db_state["db_fallback_reason"] = reason
        yield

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
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str):
            target = dist_dir / full_path
            if full_path and target.is_file():
                return FileResponse(str(target))
            return FileResponse(str(dist_dir / "index.html"))

    return app


app = create_app()
