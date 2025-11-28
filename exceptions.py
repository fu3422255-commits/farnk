from datetime import datetime

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
import logging
import traceback
from typing import Any, Dict

logger = logging.getLogger(__name__)


class CustomHTTPException(HTTPException):
    """自定义HTTP异常"""

    def __init__(
            self,
            status_code: int,
            detail: Any = None,
            error_code: str = None,
            request_id: str = None
    ):
        super().__init__(status_code=status_code, detail=detail)
        self.error_code = error_code
        self.request_id = request_id


class DatabaseConnectionError(CustomHTTPException):
    """数据库连接异常"""

    def __init__(self, detail: str = "数据库连接失败", request_id: str = None):
        super().__init__(
            status_code=503,
            detail=detail,
            error_code="DATABASE_CONNECTION_ERROR",
            request_id=request_id
        )


class CacheConnectionError(CustomHTTPException):
    """缓存连接异常"""

    def __init__(self, detail: str = "缓存服务不可用", request_id: str = None):
        super().__init__(
            status_code=503,
            detail=detail,
            error_code="CACHE_CONNECTION_ERROR",
            request_id=request_id
        )


class ValidationError(CustomHTTPException):
    """数据验证异常"""

    def __init__(self, detail: str = "数据验证失败", request_id: str = None):
        super().__init__(
            status_code=400,
            detail=detail,
            error_code="VALIDATION_ERROR",
            request_id=request_id
        )


class AuthenticationError(CustomHTTPException):
    """认证异常"""

    def __init__(self, detail: str = "认证失败", request_id: str = None):
        super().__init__(
            status_code=401,
            detail=detail,
            error_code="AUTHENTICATION_ERROR",
            request_id=request_id
        )


class UnauthorizedError(CustomHTTPException):
    """未授权异常"""

    def __init__(self, detail: str = "未授权", request_id: str = None):
        super().__init__(
            status_code=401,
            detail=detail,
            error_code="UNAUTHORIZED",
            request_id=request_id
        )


class PermissionDeniedError(CustomHTTPException):
    """权限拒绝异常"""

    def __init__(self, detail: str = "权限不足", request_id: str = None):
        super().__init__(
            status_code=403,
            detail=detail,
            error_code="PERMISSION_DENIED",
            request_id=request_id
        )


class ResourceNotFoundError(CustomHTTPException):
    """资源未找到异常"""

    def __init__(self, detail: str = "资源未找到", request_id: str = None):
        super().__init__(
            status_code=404,
            detail=detail,
            error_code="RESOURCE_NOT_FOUND",
            request_id=request_id
        )


class RateLimitExceededError(CustomHTTPException):
    """限流异常"""

    def __init__(self, detail: str = "请求频率超限", request_id: str = None):
        super().__init__(
            status_code=429,
            detail=detail,
            error_code="RATE_LIMIT_EXCEEDED",
            request_id=request_id
        )


async def handle_api_errors(request: Request, exc: Exception) -> JSONResponse:
    """统一异常处理器"""

    # 获取请求ID
    request_id = getattr(request.state, 'request_id', 'unknown')

    if isinstance(exc, CustomHTTPException):
        # 自定义异常
        status_code = exc.status_code
        detail = exc.detail
        error_code = exc.error_code

    elif isinstance(exc, RequestValidationError):
        # 请求验证异常
        status_code = 422
        detail = "请求数据格式错误"
        error_code = "REQUEST_VALIDATION_ERROR"
        logger.warning(f"[{request_id}] Validation error: {exc.errors()}")

    elif isinstance(exc, StarletteHTTPException):
        # FastAPI/Starlette HTTP异常
        status_code = exc.status_code
        detail = exc.detail
        error_code = f"HTTP_{status_code}"

    else:
        # 未处理的异常
        status_code = 500
        detail = "服务器内部错误"
        error_code = "INTERNAL_SERVER_ERROR"

        # 记录错误详情
        logger.error(
            f"[{request_id}] Unhandled exception: {str(exc)}\n"
            f"Traceback: {traceback.format_exc()}"
        )

    # 构建响应
    response_data = {
        "ok": False,
        "error": detail,
        "error_code": error_code,
        "request_id": request_id,
        "timestamp": datetime.utcnow().isoformat()
    }

    return JSONResponse(
        status_code=status_code,
        content=response_data
    )


def handle_api_error(request_id: str, exc: Exception, context: str) -> None:
    """统一的错误处理和日志记录"""
    logger.error(f"[{request_id}] Error in {context}: {str(exc)}", exc_info=True)

    if isinstance(exc, HTTPException):
        raise exc

    # 根据错误类型提供更详细的错误信息
    error_msg = str(exc).lower()

    if "table" in error_msg and "doesn't exist" in error_msg:
        detail = f"数据库表不存在: {context}"
    elif "connection" in error_msg:
        detail = f"数据库连接错误: {context}"
    elif "syntax" in error_msg:
        detail = f"SQL语法错误: {context}"
    elif "timeout" in error_msg or "maximum execution time" in error_msg:
        detail = f"查询超时: {context}"
    elif "permission" in error_msg or "access denied" in error_msg:
        detail = f"数据库权限不足: {context}"
    else:
        detail = f"服务器内部错误: {context}"

    raise CustomHTTPException(
        status_code=500,
        detail=detail,
        request_id=request_id
    )


# 导出
__all__ = [
    'CustomHTTPException',
    'DatabaseConnectionError',
    'CacheConnectionError',
    'ValidationError',
    'AuthenticationError',
    'UnauthorizedError',  # ✅ 添加这行
    'PermissionDeniedError',
    'ResourceNotFoundError',
    'RateLimitExceededError',
    'handle_api_errors',
    'handle_api_error'
]
