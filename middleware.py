# middleware.py - 修复后

import time
import uuid
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.cors import CORSMiddleware
import logging

from .config import settings

logger = logging.getLogger(__name__)


class RequestIDMiddleware(BaseHTTPMiddleware):
    """请求ID中间件"""

    async def dispatch(self, request: Request, call_next):
        # 生成请求ID
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id

        # 处理请求
        response = await call_next(request)

        # 添加请求ID到响应头
        response.headers["X-Request-ID"] = request_id

        return response


class TimingMiddleware(BaseHTTPMiddleware):
    """响应时间中间件"""

    async def dispatch(self, request: Request, call_next):
        start_time = time.time()

        response = await call_next(request)

        process_time = time.time() - start_time
        response.headers["X-Process-Time"] = str(process_time)

        # 记录慢请求
        if process_time > 5.0:  # 5秒阈值
            logger.warning(
                f"Slow request: {request.method} {request.url} "
                f"took {process_time:.2f}s"
            )

        return response


# ❌ 删除 DatabaseConnectionMiddleware
# 数据库连接应该通过 FastAPI 的依赖注入系统管理
# 使用 get_db() 依赖自动处理连接的创建和关闭


class LoggingMiddleware(BaseHTTPMiddleware):
    """请求日志中间件"""

    async def dispatch(self, request: Request, call_next):
        # 记录请求开始
        logger.info(
            f"Request started: {request.method} {request.url} "
            f"Client: {request.client.host if request.client else 'unknown'}"
        )

        try:
            response = await call_next(request)

            # 记录请求完成
            logger.info(
                f"Request completed: {request.method} {request.url} "
                f"Status: {response.status_code}"
            )

            return response

        except Exception as exc:
            # 记录请求异常
            logger.error(
                f"Request failed: {request.method} {request.url} "
                f"Error: {str(exc)}"
            )
            raise


def setup_cors_middleware(app):
    """设置CORS中间件"""
    # ✅ 改进：更严格的 CORS 配置
    cors_origins = settings.cors_origins

    # 在生产环境中，不应该使用 "*"
    if settings.environment == "production" and cors_origins == "*":
        logger.warning(
            "⚠️  Using wildcard CORS in production is not recommended"
        )
        # 可以设置为具体的域名列表
        # cors_origins = ["https://yourdomain.com"]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins if isinstance(cors_origins, list) else [cors_origins],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],  # 明确指定
        allow_headers=["*"],
        max_age=3600,  # 预检请求缓存时间
    )


def setup_common_middleware(app):
    """设置通用中间件"""
    # CORS
    setup_cors_middleware(app)

    # 自定义中间件
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(TimingMiddleware)
    # ❌ 不再添加 DatabaseConnectionMiddleware
    app.add_middleware(LoggingMiddleware)