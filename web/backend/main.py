"""
FastAPI 主应用入口
"""

import sys
import os
from pathlib import Path

# 添加项目根目录到 Python 路径（确保可以导入 web 模块）
project_root = Path(__file__).parent.parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from cloudlens.runtime_config import load_environment

load_environment(project_root)

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
import logging
import os

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

from contextlib import asynccontextmanager
import asyncio


@asynccontextmanager
async def lifespan(app):
    from cloudlens.core.bill_sync import run_due
    from cloudlens.core.services.renewal_watch import run_due as check_renewals

    async def worker():
        while True:
            try:
                await asyncio.to_thread(run_due)
            except Exception as exc:
                logger.error("Daily bill sync failed: %s", type(exc).__name__)
            try:
                await asyncio.to_thread(check_renewals)
            except Exception as exc:
                logger.error("Daily renewal watch failed: %s", type(exc).__name__)
            try:
                from cloudlens.core.enterprise_jobs import tick
                await asyncio.to_thread(tick)
            except Exception as exc:
                logger.error("Enterprise scheduler failed: %s",type(exc).__name__)
            try:
                from cloudlens.core.backup_manager import scheduled_backup
                await asyncio.to_thread(scheduled_backup)
            except Exception as exc:
                logger.error("Daily backup failed: %s", type(exc).__name__)
            await asyncio.sleep(900)

    task = asyncio.create_task(worker())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


app = FastAPI(
    lifespan=lifespan,
    title="CloudLens API",
    description="云资源成本优化与分析平台 API",
    version="2.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json"
)

# API 限流配置（全局）
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# CORS 配置（优化：支持环境变量配置）
cors_origins = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["*"],
)

# 必需路由加载失败时直接报告启动错误，避免健康检查通过但业务路由缺失。
from web.backend.api import get_api_router
from web.backend.api_auth import router as auth_router
from web.backend.api_backup import router as backup_router
from web.backend.health import router as health_router

from fastapi import Depends
from web.backend.auth_middleware import require_admin
from web.backend.enterprise import router as enterprise_router

# Legacy handlers use global account context. Tenant users have scoped routes only.
app.include_router(get_api_router(), dependencies=[Depends(require_admin)])
for router in (health_router, enterprise_router, auth_router, backup_router):
    app.include_router(router)


# OpenAPI 自定义配置
def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    openapi_schema = get_openapi(
        title="CloudLens API",
        version="2.0.0",
        description="云资源成本优化与分析平台 API 文档",
        routes=app.routes,
    )
    app.openapi_schema = openapi_schema
    return app.openapi_schema

app.openapi = custom_openapi

@app.get("/")
async def root():
    """API 根路径"""
    return {
        "name": "CloudLens API",
        "version": "2.1.0",
        "docs": "/docs",
        "redoc": "/redoc",
        "health": "/health",
        "ready": "/ready"
    }

# 注意：/health 和 /ready 端点已在 health.py 中定义
# 如需额外的根级别健康检查，可以在这里添加

@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    """处理404错误，返回更友好的错误信息
    
    注意：只有当路由真正未找到时才使用此处理器。
    如果路由匹配成功但业务逻辑返回404（如资源不存在），
    应该直接返回业务逻辑的响应，而不是使用此处理器。
    """
    # 检查是否是HTTPException（业务逻辑返回的404）
    from fastapi import HTTPException
    if isinstance(exc, HTTPException):
        # 这是业务逻辑返回的404，直接返回原始响应
        return JSONResponse(
            status_code=404,
            content={"detail": exc.detail}
        )
    
    # 这是真正的路由未找到
    return JSONResponse(
        status_code=404,
        content={
            "detail": f"API端点不存在: {request.method} {request.url.path}",
            "error": "Not Found",
            "path": request.url.path,
            "method": request.method
        }
    )

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """处理请求验证错误"""
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={
            "detail": exc.errors(),
            "error": "Validation Error",
            "path": request.url.path
        }
    )

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)
