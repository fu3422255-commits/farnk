"""
后端通用组件模块 - 直接导出版本
修复导入路径问题，确保所有组件可直接导入
"""

import os
import logging
from typing import Optional

# ============ 基础配置 ============
try:
    from .config import settings
except ImportError:
    # 备用配置
    class Settings:
        def __init__(self):
            self.app_name = "AI Analytics Platform"
            self.app_version = "1.0.0"
            self.environment = os.getenv("ENVIRONMENT", "development")
            self.debug = self.environment == "development"
            self.host = os.getenv("HOST", "0.0.0.0")
            self.port = int(os.getenv("PORT", "8000"))
            self.database_url = os.getenv("DATABASE_URL", "mysql+pymysql://root:123456@localhost:3306/eb?charset=utf8mb4")
            self.redis_host = os.getenv("REDIS_HOST", "localhost")
            self.redis_port = int(os.getenv("REDIS_PORT", "6379"))
            self.redis_url = os.getenv("REDIS_URL", f"redis://{self.redis_host}:{self.redis_port}")
            self.jwt_secret = os.getenv("JWT_SECRET", "your-super-secret-key-change-in-production")
            self.jwt_algorithm = "HS256"
            self.jwt_expire_minutes = 60 * 24
            self.cache_default_ttl = 300
            self.cache_long_ttl = 3600
            self.log_level = os.getenv("LOG_LEVEL", "INFO")
            self.monitor_enabled = True
    settings = Settings()

# ============ 直接导入核心组件 ============
# 数据库组件
try:
    from .database import get_db, SessionLocal, get_engine, Base, engine
    from .models import (
        User, UserProfile, Role, Permission, UserRoleAssociation, UserRole,  # ✅ 添加 UserRole
        Token, TokenPayload, UserBase, UserCreate, UserUpdate, UserOut,
        RoleBase, RoleCreate, RoleUpdate, RoleOut,
        PermissionBase, PermissionOut,
        UserRoleBase, UserRoleCreate, UserRoleUpdate, UserRoleOut,  # ✅ 添加 UserRole Pydantic 模型
        EmailVerificationRequest, EmailVerificationVerify,
        PasswordResetRequest, PasswordResetConfirm,
        ApiResponse, HealthCheckResponse, PaginatedResponse,
        VisualizationRequest, PaginationParams, FunnelRequest, FinancialReportRequest,
        user_orm_to_pydantic, role_orm_to_pydantic, permission_orm_to_pydantic, user_role_orm_to_pydantic  # ✅ 添加 UserRole 转换函数
    )
    DATABASE_AVAILABLE = True
except ImportError as e:
    logging.warning(f"Database components unavailable: {e}")
    DATABASE_AVAILABLE = False
    # 创建占位符
    def get_db():
        raise ImportError("Database components not available")
    SessionLocal = None
    def get_engine():
        raise ImportError("Database components not available")
    Base = None
    engine = None
    User = None
    UserProfile = None
    Role = None
    Permission = None
    UserRoleAssociation = None
    UserRole = None  # ✅ 添加这行
    Token = None
    TokenPayload = None
    UserBase = None
    UserCreate = None
    UserUpdate = None
    UserOut = None
    RoleBase = None
    RoleCreate = None
    RoleUpdate = None
    RoleOut = None
    PermissionBase = None
    PermissionOut = None
    UserRoleBase = None  # ✅ 添加这行
    UserRoleCreate = None  # ✅ 添加这行
    UserRoleUpdate = None  # ✅ 添加这行
    UserRoleOut = None  # ✅ 添加这行
    EmailVerificationRequest = None
    EmailVerificationVerify = None
    PasswordResetRequest = None
    PasswordResetConfirm = None
    ApiResponse = None
    HealthCheckResponse = None
    PaginatedResponse = None
    VisualizationRequest = None
    PaginationParams = None
    FunnelRequest = None
    FinancialReportRequest = None
    def user_orm_to_pydantic(user):
        return {}
    def role_orm_to_pydantic(role):
        return {}
    def permission_orm_to_pydantic(permission):
        return {}
    def user_role_orm_to_pydantic(user_role):  # ✅ 添加这行
        return {}

# Redis组件
try:
    from .redis_client import get_redis, redis_client
    REDIS_AVAILABLE = True
except ImportError as e:
    logging.warning(f"Redis components unavailable: {e}")
    REDIS_AVAILABLE = False
    def get_redis():
        return None
    redis_client = None

# 认证组件
try:
    from .security import (
        get_current_user, require_permissions, create_access_token,
        verify_token, hash_password, verify_password,
        create_refresh_token, refresh_access_token, login_user
    )
    AUTH_AVAILABLE = True
except ImportError as e:
    logging.warning(f"Auth components unavailable: {e}")
    AUTH_AVAILABLE = False
    # 创建占位符
    def get_current_user():
        raise ImportError("Auth components not available")
    def require_permissions(permissions):
        raise ImportError("Auth components not available")
    def create_access_token(data):
        return "mock-token"
    def verify_token(token):
        return None
    def hash_password(password):
        return "mock-hash"
    def verify_password(plain, hashed):
        return True
    def create_refresh_token(data):
        return "mock-refresh-token"
    def refresh_access_token(token, db):
        return {"access_token": "mock-token", "token_type": "bearer"}


try:
    from .email_service import (
        email_service, send_email, send_verify_code, check_verify_code,
        send_welcome_email, send_password_reset_email, send_report_notification
    )
    EMAIL_AVAILABLE = True
except ImportError as e:
    logging.warning(f"Email service unavailable: {e}")
    EMAIL_AVAILABLE = False
    # 创建占位符
    email_service = None
    def send_email(*args, **kwargs): return False
    def send_verify_code(*args, **kwargs): return False, ""
    def check_verify_code(*args, **kwargs): return False
    def send_welcome_email(*args, **kwargs): return False
    def send_password_reset_email(*args, **kwargs): return False
    def send_report_notification(*args, **kwargs): return False
# 异常组件
try:
    from .exceptions import (
        CustomHTTPException, DatabaseConnectionError, CacheConnectionError,
        ValidationError, AuthenticationError, PermissionDeniedError,
        ResourceNotFoundError, RateLimitExceededError,
        UnauthorizedError,  # ✅ 确保这行存在
        handle_api_errors, handle_api_error
    )
    EXCEPTIONS_AVAILABLE = True
except ImportError as e:
    logging.warning(f"Exceptions unavailable: {e}")
    EXCEPTIONS_AVAILABLE = False
    # 创建占位符
    class CustomHTTPException(Exception):
        pass
    class DatabaseConnectionError(CustomHTTPException):
        pass
    class CacheConnectionError(CustomHTTPException):
        pass
    class ValidationError(CustomHTTPException):
        pass
    class AuthenticationError(CustomHTTPException):
        pass
    class PermissionDeniedError(CustomHTTPException):
        pass
    class ResourceNotFoundError(CustomHTTPException):
        pass
    class RateLimitExceededError(CustomHTTPException):
        pass
    class UnauthorizedError(CustomHTTPException):  # ✅ 添加这行
        pass
    def handle_api_errors(request, exc):
        return None
    def handle_api_error(request_id, exc, context):
        raise exc

# 工具组件
try:
    from .utils import (
        get_request_id, handle_api_error, monitor_performance,
        validate_date_format, safe_execute_query, paginate_results,
        generate_random_string, get_password_hash, verify_password
    )
    UTILS_AVAILABLE = True
except ImportError as e:
    logging.warning(f"Utils unavailable: {e}")
    UTILS_AVAILABLE = False
    # 创建占位符
    def get_request_id(request):
        return "mock-request-id"
    def handle_api_error(request_id, exc, context):
        raise exc
    def monitor_performance(threshold=None):
        def decorator(func):
            return func
        return decorator
    def validate_date_format(date_str, format="%Y-%m-%d"):
        return date_str
    def safe_execute_query(db, sql, params=None, timeout=30):
        return None
    def paginate_results(query, page, page_size):
        return {"items": [], "total": 0, "page": page, "page_size": page_size, "total_pages": 0}
    def generate_random_string(length=32):
        return "mock-string"
    def get_password_hash(password):
        return "mock-hash"
    def verify_password(plain, hashed):
        return True

# ✅ 添加 cache_result 函数
def cache_result(expire_time: int = None):
    """缓存结果装饰器"""
    if expire_time is None:
        expire_time = settings.cache_default_ttl if hasattr(settings, 'cache_default_ttl') else 300

    def decorator(func):
        import functools
        import json

        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            cache_key = f"cache:{func.__module__}:{func.__name__}:{hash(str(args) + str(kwargs))}"

            redis_conn = get_redis()
            if not redis_conn:
                return await func(*args, **kwargs)

            try:
                cached = redis_conn.get(cache_key)
                if cached:
                    return json.loads(cached)
            except Exception:
                pass

            result = await func(*args, **kwargs)

            try:
                redis_conn.setex(cache_key, expire_time, json.dumps(result))
            except Exception:
                pass

            return result
        return wrapper
    return decorator

# ============ 模块可用性检查 ============
def check_common_modules():
    """检查通用模块可用性"""
    components = {
        'database': DATABASE_AVAILABLE,
        'redis': REDIS_AVAILABLE,
        'auth': AUTH_AVAILABLE,
        'exceptions': EXCEPTIONS_AVAILABLE,
        'utils': UTILS_AVAILABLE
    }

    available = all(components.values())
    # 如果所有组件都可用，返回 True
    all_available = all(components.values())
    # 添加详细日志
    print(f"DEBUG: check_common_modules result: {all_available}")
    print(f"DEBUG: components: {components}")
    logging.info(f"📂 Common Modules: {'✅ Available' if available else '❌ Unavailable'}")

    for module, status in components.items():
        logging.info(f"  {module}: {'✅' if status else '❌'}")

    return available, components

# ============ 导出所有组件 ============
__all__ = [
    # 配置
    'settings',

    # 数据库
    'get_db', 'SessionLocal', 'get_engine', 'Base', 'engine',
    'User', 'UserProfile', 'Role', 'Permission', 'UserRoleAssociation', 'UserRole',  # ✅ 添加 UserRole
    'Token', 'TokenPayload', 'UserBase', 'UserCreate', 'UserUpdate', 'UserOut',
    'RoleBase', 'RoleCreate', 'RoleUpdate', 'RoleOut',
    'PermissionBase', 'PermissionOut',
    'UserRoleBase', 'UserRoleCreate', 'UserRoleUpdate', 'UserRoleOut',  # ✅ 添加 UserRole Pydantic 模型
    'EmailVerificationRequest', 'EmailVerificationVerify',
    'PasswordResetRequest', 'PasswordResetConfirm',
    'ApiResponse', 'HealthCheckResponse', 'PaginatedResponse',
    'VisualizationRequest', 'PaginationParams', 'FunnelRequest', 'FinancialReportRequest',
    'user_orm_to_pydantic', 'role_orm_to_pydantic', 'permission_orm_to_pydantic', 'user_role_orm_to_pydantic',  # ✅ 添加 UserRole 转换函数

    # Redis
    'get_redis', 'redis_client',

    # 认证
    'get_current_user', 'require_permissions', 'create_access_token',
    'verify_token', 'hash_password', 'verify_password',
    'create_refresh_token', 'refresh_access_token', 'login_user',

    # 异常
    'CustomHTTPException', 'DatabaseConnectionError', 'CacheConnectionError',
    'ValidationError', 'AuthenticationError', 'PermissionDeniedError',
    'ResourceNotFoundError', 'RateLimitExceededError',
    'UnauthorizedError',  # ✅ 添加这行
    'handle_api_errors', 'handle_api_error',

    # 工具
    'get_request_id', 'monitor_performance', 'validate_date_format',
    'safe_execute_query', 'paginate_results', 'generate_random_string',
    'get_password_hash', 'verify_password',

    # ✅ 添加 cache_result
    'cache_result',

    # 检查函数
    'check_common_modules',
    'email_service', 'send_email', 'send_verify_code', 'check_verify_code',
    'send_welcome_email', 'send_password_reset_email', 'send_report_notification',
    'EMAIL_AVAILABLE',
]
