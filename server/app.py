"""FastAPI 应用装配：路由注册、开发 CORS、前端 SPA 静态托管与 fallback。"""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .deps import REPO_ROOT
from .routers import cards, characters, rulesets, sessions, studio, system

# -------------------- 应用构造 --------------------


def create_app() -> FastAPI:
    """创建并配置 FastAPI 实例。"""
    app = FastAPI(title="DM-KP 单人跑团平台 API", version="1.0.0")

    # 开发期允许 Vite 默认端口跨域访问
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:4173",
            "http://localhost:4173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 注册业务路由
    app.include_router(system.router)
    app.include_router(rulesets.router)
    app.include_router(sessions.router)
    app.include_router(cards.router)
    app.include_router(characters.router)
    app.include_router(studio.router)

    # 托管前端构建产物（web/dist 存在时启用）
    _mount_spa(app, REPO_ROOT / "web" / "dist")
    return app


def _mount_spa(app: FastAPI, dist_dir: Path) -> None:
    """挂载 Vite 构建产物并配置 SPA history fallback（不吞掉 /api/* 404）。"""
    if not dist_dir.is_dir():
        return

    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    index_file = dist_dir / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if full_path:
            candidate = (dist_dir / full_path).resolve()
            try:
                candidate.relative_to(dist_dir.resolve())
            except ValueError:
                raise HTTPException(status_code=404, detail="Not found")
            if candidate.is_file():
                return FileResponse(candidate)
        if index_file.is_file():
            return FileResponse(index_file)
        raise HTTPException(status_code=404, detail="Frontend build not found")


app = create_app()
