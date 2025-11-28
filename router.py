import logging
import hashlib
import time
import re
import json
import mimetypes
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple
from io import BytesIO
from pathlib import Path
import asyncio
from concurrent.futures import ThreadPoolExecutor

from fastapi import (
    APIRouter,
    HTTPException,
    Depends,
    Request,
    Response,
    status,
    Query,
    File,
    UploadFile,
)
from fastapi.security import HTTPBearer
from pydantic import BaseModel, Field, ConfigDict, field_validator, EmailStr
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from PIL import Image

from backend.common import (
    settings,
    get_db,
    SessionLocal,
    get_redis,
    get_current_user,
    require_permissions,
    create_access_token,
    verify_password,
    get_password_hash,
    monitor_performance,
    get_request_id,
    generate_random_string,
    handle_api_error,
    CustomHTTPException,
    ValidationError,
    ResourceNotFoundError,
    UnauthorizedError,
    PaginationParams,
    User,
    UserCreate,
    UserUpdate,
    UserProfile,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/users",
    tags=["users"],
    responses={
        400: {"description": "Bad request"},
        401: {"description": "Unauthorized"},
        403: {"description": "Forbidden"},
        404: {"description": "User not found"},
        409: {"description": "Conflict - resource already exists"},
        429: {"description": "Rate limit exceeded"},
        500: {"description": "Internal server error"},
    },
)

security = HTTPBearer(auto_error=False)

# ============ 常量配置 ============

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
USERNAME_MIN_LENGTH = 3
USERNAME_MAX_LENGTH = 50
MAX_LOGIN_ATTEMPTS = 5
LOGIN_LOCKOUT_DURATION = 15 * 60  # 秒
AVATAR_MAX_SIZE = 2 * 1024 * 1024  # 2MB
ALLOWED_AVATAR_TYPES = ["image/jpeg", "image/png", "image/gif", "image/webp"]
ALLOWED_AVATAR_EXTENSIONS = [".jpg", ".jpeg", ".png", ".gif", ".webp"]

# Rate limiting constants
RATE_LIMIT_REGISTER = 3          # 每小时注册次数限制
RATE_LIMIT_VERIFY_EMAIL = 5      # 每小时邮箱验证次数限制
RATE_LIMIT_FORGOT_PASSWORD = 3   # 每小时忘记密码次数限制
RATE_LIMIT_RESEND_CODE = 5       # 每小时重发验证码次数限制

# 用户名、密码校验
USERNAME_REGEX = re.compile(r"^[a-zA-Z0-9_-]{3,50}$")
BLOCKED_EMAIL_DOMAINS = [
    "tempmail.com",
    "10minutemail.com",
    "guerrillamail.com",
    "throwaway.email",
    "temp-mail.org",
    "mailinator.com",
    "trashmail.com",
    "temp-mail.io",
]

# 线程池用于异步DB操作
_thread_pool = ThreadPoolExecutor(max_workers=10)


# ============ 工具函数 ============

async def run_in_thread(func, *args, **kwargs):
    """在线程池中运行同步函数"""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_thread_pool, lambda: func(*args, **kwargs))


def validate_password_strength(password: str) -> Tuple[bool, Optional[str]]:
    """验证密码强度"""
    if len(password) < PASSWORD_MIN_LENGTH:
        return False, f"密码长度不能少于{PASSWORD_MIN_LENGTH}位"
    if len(password) > PASSWORD_MAX_LENGTH:
        return False, f"密码长度不能超过{PASSWORD_MAX_LENGTH}位"
    if not re.search(r"[a-z]", password):
        return False, "密码必须包含小写字母"
    if not re.search(r"[A-Z]", password):
        return False, "密码必须包含大写字母"
    if not re.search(r"\d", password):
        return False, "密码必须包含数字"
    if not re.search(r"[@$!%*?&#^()_+=\-\[\]{};:,.<>]", password):
        return False, "密码必须包含特殊字符"
    return True, None


def validate_username(username: str) -> Tuple[bool, Optional[str]]:
    """验证用户名格式"""
    if len(username) < USERNAME_MIN_LENGTH:
        return False, f"用户名长度不能少于{USERNAME_MIN_LENGTH}位"
    if len(username) > USERNAME_MAX_LENGTH:
        return False, f"用户名长度不能超过{USERNAME_MAX_LENGTH}位"
    if not USERNAME_REGEX.match(username):
        return False, "用户名只能包含字母、数字、下划线和连字符"
    return True, None


def is_disposable_email(email: str) -> bool:
    """检查是否为临时邮箱"""
    domain = email.split("@")[1].lower() if "@" in email else ""
    return domain in BLOCKED_EMAIL_DOMAINS


def sanitize_search_input(search: str) -> str:
    """清理搜索输入"""
    if not search:
        return ""
    sanitized = re.sub(r"[^a-zA-Z0-9\s\-_@.]", "", search)
    return sanitized.strip()[:100]


def hash_token(token: str) -> str:
    """哈希令牌用于安全存储"""
    return hashlib.sha256(token.encode()).hexdigest()


def serialize_user_for_cache(user: User) -> str:
    """序列化用户对象用于缓存（不包含敏感信息）"""
    user_dict = {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "role": user.role,
        "is_active": user.is_active,
        "is_verified": user.is_verified,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "updated_at": user.updated_at.isoformat() if user.updated_at else None,
        "last_login": user.last_login.isoformat() if user.last_login else None,
    }
    return json.dumps(user_dict)


def deserialize_user_from_cache(cached_data: str) -> Dict[str, Any]:
    """反序列化缓存的用户数据（当前仅用于日志/调试，不直接返回给调用方）"""
    return json.loads(cached_data)


def validate_image(content: bytes) -> Tuple[bool, Optional[str]]:
    """验证图片内容"""
    try:
        img = Image.open(BytesIO(content))
        if img.format.lower() not in ["jpeg", "jpg", "png", "gif", "webp"]:
            return False, f"不支持的图片格式: {img.format}"
        max_dimension = 4096
        if img.width > max_dimension or img.height > max_dimension:
            return False, f"图片尺寸不能超过{max_dimension}x{max_dimension}"
        img.verify()
        return True, None
    except Exception as e:
        return False, f"图片验证失败: {str(e)}"


def build_user_response(user: User) -> Dict[str, Any]:
    """构造统一的用户响应字典"""
    return {
        "id": str(user.id),
        "username": user.username,
        "email": user.email,
        "role": user.role,
        "is_active": bool(getattr(user, "is_active", False)),
        "is_superuser": bool(getattr(user, "is_superuser", False)),
        "is_verified": bool(getattr(user, "is_verified", False)),
        "permissions": getattr(user, "permissions", {}) or {},
        "created_at": user.created_at,
        "updated_at": user.updated_at,
        "last_login": user.last_login,
        "profile": {
            "id": str(user.profile.id) if user.profile else None,
            "full_name": user.profile.full_name if user.profile else None,
            "avatar_url": user.profile.avatar_url if user.profile else None,
            "bio": user.profile.bio if user.profile else None,
            "location": user.profile.location if user.profile else None,
            "website": user.profile.website if user.profile else None,
            "phone": user.profile.phone if user.profile else None,
            "company": user.profile.company if user.profile else None,
            "job_title": user.profile.job_title if user.profile else None,
            "created_at": user.profile.created_at if user.profile else None,
            "updated_at": user.profile.updated_at if user.profile else None,
        }
        if user.profile
        else None,
    }


# ============ 速率限制 ============

class RateLimiter:
    """速率限制器"""

    def __init__(self):
        self.redis_client = get_redis()
        self.prefix = "rate_limit:"

    async def check_rate_limit(
        self,
        key: str,
        limit: int,
        window: int = 3600,
    ) -> Tuple[bool, int]:
        if not self.redis_client:
            return True, limit

        try:
            rate_key = f"{self.prefix}{key}"
            current = self.redis_client.get(rate_key)

            if current is None:
                self.redis_client.setex(rate_key, window, 1)
                return True, limit - 1

            current = int(current)
            if current >= limit:
                return False, 0

            self.redis_client.incr(rate_key)
            return True, limit - current - 1

        except Exception as e:
            logger.error(f"Rate limit check error: {e}")
            return True, limit

    async def reset_rate_limit(self, key: str) -> bool:
        if not self.redis_client:
            return False
        try:
            rate_key = f"{self.prefix}{key}"
            self.redis_client.delete(rate_key)
            return True
        except Exception as e:
            logger.error(f"Rate limit reset error: {e}")
            return False


rate_limiter = RateLimiter()


async def check_rate_limit(
    request: Request,
    limit: int,
    identifier_type: str = "ip",
) -> None:
    """检查速率限制"""
    if identifier_type == "ip":
        identifier = request.client.host if request.client else "unknown"
    else:
        identifier = getattr(request.state, "user_id", "unknown")

    key = f"{request.url.path}:{identifier}"
    is_allowed, _ = await rate_limiter.check_rate_limit(key, limit)

    if not is_allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="请求过于频繁，请稍后再试",
        )


# ============ Pydantic 请求/响应模型 ============

class LoginRequest(BaseModel):
    """登录请求模型"""
    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(..., min_length=1, max_length=100, description="用户名或邮箱")
    password: str = Field(..., min_length=1, description="密码")
    remember_me: bool = Field(False, description="记住我")

    @field_validator("username")
    @classmethod
    def validate_username_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("用户名不能为空")
        return v.strip()


class RefreshTokenRequest(BaseModel):
    """刷新令牌请求模型"""
    refresh_token: str = Field(..., min_length=1, description="刷新令牌")


class ChangePasswordRequest(BaseModel):
    """修改密码请求模型"""
    current_password: str = Field(..., description="当前密码")
    new_password: str = Field(
        ...,
        min_length=PASSWORD_MIN_LENGTH,
        max_length=PASSWORD_MAX_LENGTH,
        description="新密码",
    )
    confirm_password: str = Field(..., description="确认密码")

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, v: str) -> str:
        is_valid, error_msg = validate_password_strength(v)
        if not is_valid:
            raise ValueError(error_msg)
        return v

    @field_validator("confirm_password")
    @classmethod
    def validate_passwords_match(cls, v: str, info) -> str:
        if "new_password" in info.data and v != info.data["new_password"]:
            raise ValueError("新密码和确认密码不匹配")
        return v


class ResetPasswordRequest(BaseModel):
    """重置密码请求模型"""
    email: EmailStr = Field(..., description="邮箱")
    token: str = Field(..., min_length=1, description="重置令牌")
    new_password: str = Field(
        ...,
        min_length=PASSWORD_MIN_LENGTH,
        max_length=PASSWORD_MAX_LENGTH,
        description="新密码",
    )

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, v: str) -> str:
        is_valid, error_msg = validate_password_strength(v)
        if not is_valid:
            raise ValueError(error_msg)
        return v

    @field_validator("email")
    @classmethod
    def validate_email_not_disposable(cls, v: EmailStr) -> EmailStr:
        if is_disposable_email(v):
            raise ValueError("不允许使用临时邮箱")
        return v


class ForgotPasswordRequest(BaseModel):
    """忘记密码请求模型"""
    email: EmailStr = Field(..., description="邮箱")

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, v: EmailStr) -> EmailStr:
        if not v or "@" not in v:
            raise ValueError("邮箱格式不正确")
        return v.lower()


class UserCreateExtended(UserCreate):
    """扩展的用户创建模型"""
    model_config = ConfigDict(str_strip_whitespace=True)

    role: str = Field("user", description="用户角色")

    @field_validator("username")
    @classmethod
    def validate_username_format(cls, v: str) -> str:
        is_valid, error_msg = validate_username(v)
        if not is_valid:
            raise ValueError(error_msg)
        return v.strip()

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: EmailStr) -> EmailStr:
        email = v.lower().strip()
        if is_disposable_email(email):
            raise ValueError("不允许使用临时邮箱")
        return email

    @field_validator("password")
    @classmethod
    def validate_password_strength_(cls, v: str) -> str:
        is_valid, error_msg = validate_password_strength(v)
        if not is_valid:
            raise ValueError(error_msg)
        return v

    @field_validator("role")
    @classmethod
    def validate_role(cls, v: str) -> str:
        v = v.lower().strip()
        if v not in {"user", "admin"}:
            raise ValueError("无效的角色，只能是 user 或 admin")
        return v


class UserResponse(BaseModel):
    """用户响应模型"""
    model_config = ConfigDict(from_attributes=True)

    id: str = Field(..., description="用户ID")
    username: str = Field(..., description="用户名")
    email: EmailStr = Field(..., description="邮箱")
    role: str = Field(..., description="用户角色")
    is_active: bool = Field(..., description="是否激活")
    is_superuser: bool = Field(False, description="是否超级管理员")
    is_verified: bool = Field(..., description="是否验证")
    permissions: Dict[str, Any] = Field(
        default_factory=dict, description="权限配置"
    )
    created_at: Optional[datetime] = Field(None, description="创建时间")
    updated_at: Optional[datetime] = Field(None, description="更新时间")
    last_login: Optional[datetime] = Field(None, description="最后登录时间")
    profile: Optional[Dict[str, Any]] = Field(None, description="用户资料")


class UserListResponse(BaseModel):
    """用户列表响应模型"""
    users: List[UserResponse] = Field(..., description="用户列表")
    total: int = Field(..., description="总用户数")
    page: int = Field(..., description="当前页码")
    page_size: int = Field(..., description="每页大小")
    total_pages: int = Field(..., description="总页数")


class UserProfileUpdate(BaseModel):
    """用户资料更新模型"""
    model_config = ConfigDict(str_strip_whitespace=True)

    full_name: Optional[str] = Field(None, max_length=100, description="全名")
    bio: Optional[str] = Field(None, max_length=500, description="个人简介")
    location: Optional[str] = Field(None, max_length=100, description="位置")
    website: Optional[str] = Field(None, max_length=200, description="网站")
    avatar_url: Optional[str] = Field(None, max_length=500, description="头像URL")
    phone: Optional[str] = Field(None, max_length=50, description="电话")
    company: Optional[str] = Field(None, max_length=100, description="公司")
    job_title: Optional[str] = Field(None, max_length=100, description="职位")


class VerifyEmailRequest(BaseModel):
    """验证邮箱请求模型"""
    email: EmailStr = Field(..., description="邮箱")
    code: str = Field(..., min_length=6, max_length=6, description="验证码")


class EmptyResponse(BaseModel):
    """空响应模型"""
    pass


class ForgotPasswordResponse(BaseModel):
    """忘记密码响应模型"""
    email: str = Field(..., description="邮箱地址")
    reset_token: Optional[str] = Field(None, description="重置令牌（仅开发环境）")


class UserProfileResponse(BaseModel):
    """用户资料响应模型"""
    user_id: str = Field(..., description="用户ID")
    full_name: Optional[str] = Field(None, description="全名")
    avatar_url: Optional[str] = Field(None, description="头像URL")
    bio: Optional[str] = Field(None, description="个人简介")
    location: Optional[str] = Field(None, description="位置")
    website: Optional[str] = Field(None, description="个人网站")
    phone: Optional[str] = Field(None, description="电话")
    company: Optional[str] = Field(None, description="公司")
    job_title: Optional[str] = Field(None, description="职位")
    created_at: Optional[datetime] = Field(None, description="创建时间")
    updated_at: Optional[datetime] = Field(None, description="更新时间")


class AvatarUploadResponse(BaseModel):
    """头像上传响应模型"""
    avatar_url: str = Field(..., description="头像URL")


class StatisticsResponse(BaseModel):
    """统计信息响应模型"""
    total_users: int = Field(..., description="总用户数")
    active_users: int = Field(..., description="活跃用户数")
    verified_users: int = Field(..., description="已验证用户数")
    new_users_today: int = Field(..., description="今日新增用户数")
    new_users_this_week: int = Field(..., description="本周新增用户数")
    new_users_this_month: int = Field(..., description="本月新增用户数")


class DeleteUserResponse(BaseModel):
    """删除用户响应模型"""
    deleted_user_id: str = Field(..., description="已删除的用户ID")


class LoginResponse(BaseModel):
    """登录响应数据模型"""
    model_config = ConfigDict(from_attributes=True)

    access_token: str = Field(..., description="访问令牌")
    refresh_token: str = Field(..., description="刷新令牌")
    token_type: str = Field("bearer", description="令牌类型")
    expires_in: int = Field(..., description="过期时间（秒）")
    user: Dict[str, Any] = Field(..., description="用户信息")


# ============ 外层 API 响应模型 ============

class UserApiResponse(BaseModel):
    success: bool
    message: str
    data: UserResponse
    error: Optional[str] = None
    request_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class LoginApiResponse(BaseModel):
    success: bool
    message: str
    data: LoginResponse
    error: Optional[str] = None
    request_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class EmptyApiResponse(BaseModel):
    success: bool
    message: str
    data: EmptyResponse = Field(default_factory=EmptyResponse)
    error: Optional[str] = None
    request_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class ForgotPasswordApiResponse(BaseModel):
    success: bool
    message: str
    data: ForgotPasswordResponse
    error: Optional[str] = None
    request_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class UserProfileApiResponse(BaseModel):
    success: bool
    message: str
    data: UserProfileResponse
    error: Optional[str] = None
    request_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class AvatarUploadApiResponse(BaseModel):
    success: bool
    message: str
    data: AvatarUploadResponse
    error: Optional[str] = None
    request_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class UserListApiResponse(BaseModel):
    success: bool
    message: str
    data: UserListResponse
    error: Optional[str] = None
    request_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class StatisticsApiResponse(BaseModel):
    success: bool
    message: str
    data: StatisticsResponse
    error: Optional[str] = None
    request_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


class DeleteUserApiResponse(BaseModel):
    success: bool
    message: str
    data: DeleteUserResponse
    error: Optional[str] = None
    request_id: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.utcnow)


# ============ 服务类 ============

class UserService:
    """用户服务"""

    def __init__(self, db: Session):
        self.db = db
        self.redis_client = get_redis()
        self._cache_prefix = "user:"
        self._cache_duration = 300  # 秒

    async def get_user_by_id(self, user_id: str, use_cache: bool = True) -> Optional[User]:
        """按ID获取用户，当前缓存仅用于写入，读取仅做日志用途，不改变返回类型"""
        if use_cache and self.redis_client:
            cache_key = f"{self._cache_prefix}{user_id}"
            try:
                cached_data = self.redis_client.get(cache_key)
                if cached_data:
                    logger.debug(f"Cache hit for user {user_id}")
                    # 目前不直接使用缓存的 dict 构造 ORM 对象，避免行为变化
            except Exception as e:
                logger.warning(f"Cache read error: {e}")

        try:
            user = await run_in_thread(
                self.db.query(User)
                .options(joinedload(User.profile))
                .filter(User.id == user_id)
                .first
            )

            if user and use_cache and self.redis_client:
                try:
                    cache_key = f"{self._cache_prefix}{user_id}"
                    cached_data = serialize_user_for_cache(user)
                    self.redis_client.setex(cache_key, self._cache_duration, cached_data)
                except Exception as e:
                    logger.warning(f"Cache write error: {e}")

            return user

        except Exception as e:
            logger.error(f"Error getting user by ID: {e}", exc_info=True)
            return None

    async def get_user_by_username(self, username: str) -> Optional[User]:
        try:
            return await run_in_thread(
                self.db.query(User)
                .options(joinedload(User.profile))
                .filter(User.username == username)
                .first
            )
        except Exception as e:
            logger.error(f"Error getting user by username: {e}")
            return None

    async def get_user_by_email(self, email: str) -> Optional[User]:
        try:
            return await run_in_thread(
                self.db.query(User)
                .options(joinedload(User.profile))
                .filter(User.email == email.lower())
                .first
            )
        except Exception as e:
            logger.error(f"Error getting user by email: {e}")
            return None

    async def create_user(self, user_data: UserCreateExtended) -> User:
        try:
            user = User(
                username=user_data.username,
                email=user_data.email.lower(),
                password_hash=get_password_hash(user_data.password),
                role=user_data.role,
                is_active=True,
                is_superuser=False,
                is_verified=False,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )

            def _create_in_db():
                self.db.add(user)
                self.db.flush()

                profile = UserProfile(
                    user_id=user.id,
                    full_name="",
                    avatar_url="",
                    bio="",
                    location="",
                    website="",
                    phone="",
                    company="",
                    job_title="",
                    created_at=datetime.utcnow(),
                    updated_at=datetime.utcnow(),
                )

                self.db.add(profile)
                self.db.commit()
                self.db.refresh(user)
                return user

            user = await run_in_thread(_create_in_db)

            logger.info(f"User created: {user.username} ({user.id}), role: {user.role}")
            return user

        except IntegrityError as e:
            self.db.rollback()
            error_msg = str(e).lower()
            if "username" in error_msg:
                raise ValidationError("用户名已存在")
            elif "email" in error_msg:
                raise ValidationError("邮箱已存在")
            else:
                raise ValidationError("用户创建失败，数据完整性错误")
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to create user: {e}", exc_info=True)
            raise CustomHTTPException(status_code=500, detail="用户创建失败")

    async def update_user(self, user_id: str, update_data: UserUpdate) -> Optional[User]:
        user = await self.get_user_by_id(user_id, use_cache=False)
        if not user:
            return None

        try:
            update_dict = update_data.model_dump(exclude_unset=True)
            if "email" in update_dict and update_dict["email"]:
                update_dict["email"] = update_dict["email"].lower()

            def _update_in_db():
                for field, value in update_dict.items():
                    setattr(user, field, value)
                user.updated_at = datetime.utcnow()
                self.db.commit()
                self.db.refresh(user)
                return user

            user = await run_in_thread(_update_in_db)

            if self.redis_client:
                cache_key = f"{self._cache_prefix}{user_id}"
                try:
                    self.redis_client.delete(cache_key)
                except Exception as e:
                    logger.warning(f"Cache delete error: {e}")

            logger.info(f"User updated: {user.username} ({user.id})")
            return user

        except IntegrityError as e:
            self.db.rollback()
            error_msg = str(e).lower()
            if "username" in error_msg:
                raise ValidationError("用户名已存在")
            elif "email" in error_msg:
                raise ValidationError("邮箱已存在")
            else:
                raise ValidationError("用户更新失败，数据完整性错误")
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to update user: {e}", exc_info=True)
            raise CustomHTTPException(status_code=500, detail="用户更新失败")

    async def delete_user(self, user_id: str) -> bool:
        user = await self.get_user_by_id(user_id, use_cache=False)
        if not user:
            return False

        try:
            def _delete_in_db():
                self.db.query(UserProfile).filter(UserProfile.user_id == user_id).delete()
                self.db.delete(user)
                self.db.commit()

            await run_in_thread(_delete_in_db)

            if self.redis_client:
                cache_key = f"{self._cache_prefix}{user_id}"
                try:
                    self.redis_client.delete(cache_key)
                except Exception as e:
                    logger.warning(f"Cache delete error: {e}")

            logger.info(f"User deleted: {user.username} ({user.id})")
            return True
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to delete user: {e}", exc_info=True)
            raise CustomHTTPException(status_code=500, detail="用户删除失败")

    async def authenticate_user(self, username: str, password: str) -> Optional[User]:
        user = await self.get_user_by_username(username)
        if not user:
            user = await self.get_user_by_email(username)
        if not user:
            return None
        if not verify_password(password, user.password_hash):
            return None
        if not user.is_active:
            raise UnauthorizedError("用户账户已被禁用")

        try:
            def _update_login():
                user.last_login = datetime.utcnow()
                self.db.commit()

            await run_in_thread(_update_login)
        except Exception as e:
            logger.warning(f"Failed to update last login time: {e}")

        return user

    async def change_password(self, user_id: str, current_password: str, new_password: str) -> bool:
        user = await self.get_user_by_id(user_id, use_cache=False)
        if not user:
            return False
        if not verify_password(current_password, user.password_hash):
            raise ValidationError("当前密码不正确")

        try:
            def _update_password():
                user.password_hash = get_password_hash(new_password)
                user.updated_at = datetime.utcnow()
                self.db.commit()

            await run_in_thread(_update_password)
            logger.info(f"Password changed for user: {user.username} ({user.id})")
            return True
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to change password: {e}", exc_info=True)
            raise CustomHTTPException(status_code=500, detail="密码修改失败")

    async def update_user_role(self, user_id: str, new_role: str) -> Optional[User]:
        """更新用户角色（字符串）"""
        user = await self.get_user_by_id(user_id, use_cache=False)
        if not user:
            return None

        new_role = new_role.lower().strip()
        if new_role not in {"user", "admin"}:
            raise ValidationError("无效的角色，只能是 user 或 admin")

        try:
            def _update_role():
                old_role = user.role
                user.role = new_role
                user.updated_at = datetime.utcnow()
                self.db.commit()
                self.db.refresh(user)
                return user, old_role

            user, old_role = await run_in_thread(_update_role)
            logger.info(
                f"User role updated from {old_role} to {new_role} "
                f"for user: {user.username} ({user.id})"
            )
            return user
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to update user role: {e}", exc_info=True)
            raise CustomHTTPException(status_code=500, detail="用户角色更新失败")

    async def verify_user_email(self, user_id: str) -> Optional[User]:
        user = await self.get_user_by_id(user_id, use_cache=False)
        if not user:
            return None

        try:
            def _verify_email():
                user.is_verified = True
                user.updated_at = datetime.utcnow()
                self.db.commit()
                self.db.refresh(user)
                return user

            user = await run_in_thread(_verify_email)
            logger.info(f"User email verified: {user.username} ({user.id})")
            return user
        except Exception as e:
            self.db.rollback()
            logger.error(f"Failed to verify user email: {e}", exc_info=True)
            raise CustomHTTPException(status_code=500, detail="邮箱验证失败")

    async def get_users_with_pagination(
        self,
        page: int,
        page_size: int,
        search: Optional[str] = None,
        role: Optional[str] = None,
        is_active: Optional[bool] = None,
        is_verified: Optional[bool] = None,
    ) -> Tuple[List[User], int]:
        try:
            def _query_users():
                query = self.db.query(User).options(joinedload(User.profile))

                if search:
                    search_clean = sanitize_search_input(search)
                    search_filter = or_(
                        User.username.ilike(f"%{search_clean}%"),
                        User.email.ilike(f"%{search_clean}%"),
                    )
                    query = query.filter(search_filter)

                if role:
                    query = query.filter(User.role == role)

                if is_active is not None:
                    query = query.filter(User.is_active == is_active)

                if is_verified is not None:
                    query = query.filter(User.is_verified == is_verified)

                total = query.count()
                users = (
                    query.order_by(User.created_at.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                    .all()
                )
                return users, total

            return await run_in_thread(_query_users)

        except SQLAlchemyError as e:
            logger.error(f"Database error in pagination: {e}", exc_info=True)
            raise CustomHTTPException(status_code=500, detail="数据库查询失败")
        except Exception as e:
            logger.error(f"Failed to get users with pagination: {e}", exc_info=True)
            raise CustomHTTPException(status_code=500, detail="获取用户列表失败")

    async def get_user_statistics(self) -> Dict[str, Any]:
        try:
            def _get_stats():
                total_users = self.db.query(func.count(User.id)).scalar() or 0
                active_users = (
                    self.db.query(func.count(User.id))
                    .filter(User.is_active == True)
                    .scalar()
                    or 0
                )
                verified_users = (
                    self.db.query(func.count(User.id))
                    .filter(User.is_verified == True)
                    .scalar()
                    or 0
                )

                today_start = datetime.utcnow().replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
                new_users_today = (
                    self.db.query(func.count(User.id))
                    .filter(User.created_at >= today_start)
                    .scalar()
                    or 0
                )

                week_start = today_start - timedelta(days=today_start.weekday())
                new_users_this_week = (
                    self.db.query(func.count(User.id))
                    .filter(User.created_at >= week_start)
                    .scalar()
                    or 0
                )

                month_start = today_start.replace(day=1)
                new_users_this_month = (
                    self.db.query(func.count(User.id))
                    .filter(User.created_at >= month_start)
                    .scalar()
                    or 0
                )

                return {
                    "total_users": total_users,
                    "active_users": active_users,
                    "verified_users": verified_users,
                    "new_users_today": new_users_today,
                    "new_users_this_week": new_users_this_week,
                    "new_users_this_month": new_users_this_month,
                }

            return await run_in_thread(_get_stats)

        except Exception as e:
            logger.error(f"Failed to get user statistics: {e}", exc_info=True)
            raise CustomHTTPException(status_code=500, detail="获取统计信息失败")


class AuthService:
    """认证服务 - 刷新令牌哈希存储"""

    def __init__(self):
        self.redis_client = get_redis()
        self.reset_token_prefix = "reset_token:"
        self.refresh_token_prefix = "refresh:"
        self.failed_login_prefix = "failed_login:"

    async def create_tokens(
        self,
        user: User,
        remember_me: bool = False,
    ) -> Tuple[str, str, int]:
        """创建访问令牌和刷新令牌（刷新令牌哈希存储）"""
        access_token_expires = timedelta(days=7) if remember_me else timedelta(hours=24)
        refresh_token_expires = timedelta(days=30)

        # 同时设置 sub=用户名，user_id=用户ID，方便下游获取
        access_token = create_access_token(
            data={
                "sub": user.username,
                "user_id": user.id,
                "role": user.role,
                "is_active": user.is_active,
                "is_verified": user.is_verified,
            },
            expires_delta=access_token_expires,
        )

        refresh_token = generate_random_string(64)

        if self.redis_client:
            try:
                token_hash = hash_token(refresh_token)
                refresh_token_key = f"{self.refresh_token_prefix}{user.id}:{token_hash}"

                token_data = json.dumps(
                    {
                        "user_id": user.id,
                        "created_at": datetime.utcnow().isoformat(),
                    }
                )

                self.redis_client.setex(
                    refresh_token_key,
                    int(refresh_token_expires.total_seconds()),
                    token_data,
                )
            except Exception as e:
                logger.error(f"Failed to store refresh token: {e}")

        return access_token, refresh_token, int(access_token_expires.total_seconds())

    async def verify_refresh_token(self, refresh_token: str) -> Optional[str]:
        if not self.redis_client:
            return None

        try:
            token_hash = hash_token(refresh_token)
            pattern = f"{self.refresh_token_prefix}*:{token_hash}"

            keys = list(self.redis_client.scan_iter(match=pattern, count=100))
            if not keys:
                logger.debug("Refresh token not found")
                return None

            token_data = self.redis_client.get(keys[0])
            if not token_data:
                return None

            if isinstance(token_data, bytes):
                token_data = token_data.decode()

            data = json.loads(token_data)
            return data.get("user_id")

        except Exception as e:
            logger.error(f"Failed to verify refresh token: {e}")
            return None

    async def revoke_refresh_token(self, refresh_token: str) -> bool:
        if not self.redis_client:
            return False

        try:
            token_hash = hash_token(refresh_token)
            pattern = f"{self.refresh_token_prefix}*:{token_hash}"
            keys = list(self.redis_client.scan_iter(match=pattern, count=100))

            for key in keys:
                self.redis_client.delete(key)

            logger.debug(f"Revoked {len(keys)} refresh token(s)")
            return True

        except Exception as e:
            logger.error(f"Failed to revoke refresh token: {e}")
            return False

    async def revoke_all_user_refresh_tokens(self, user_id: str) -> bool:
        if not self.redis_client:
            return False

        try:
            pattern = f"{self.refresh_token_prefix}{user_id}:*"
            keys = list(self.redis_client.scan_iter(match=pattern, count=100))
            for key in keys:
                self.redis_client.delete(key)

            logger.info(f"Revoked {len(keys)} refresh token(s) for user {user_id}")
            return True

        except Exception as e:
            logger.error(f"Failed to revoke all user refresh tokens: {e}")
            return False

    async def create_password_reset_token(self, email: str) -> Optional[str]:
        if not self.redis_client:
            logger.warning("Redis not available for password reset token")
            return None

        try:
            reset_token = generate_random_string(32)
            reset_token_key = f"{self.reset_token_prefix}{reset_token}"
            self.redis_client.setex(reset_token_key, 15 * 60, email.lower())
            logger.info(
                f"Password reset token created for email (masked): {email[:3]}***"
            )
            return reset_token
        except Exception as e:
            logger.error(f"Failed to create password reset token: {e}")
            return None

    async def verify_password_reset_token(self, reset_token: str) -> Optional[str]:
        if not self.redis_client:
            return None

        try:
            reset_token_key = f"{self.reset_token_prefix}{reset_token}"
            email = self.redis_client.get(reset_token_key)

            if email:
                self.redis_client.delete(reset_token_key)
                if isinstance(email, bytes):
                    email = email.decode()
                logger.info(
                    f"Password reset token verified for email (masked): {email[:3]}***"
                )
                return email

            logger.warning("Invalid or expired password reset token")
            return None

        except Exception as e:
            logger.error(f"Failed to verify password reset token: {e}")
            return None

    async def record_failed_login(self, username: str) -> int:
        if not self.redis_client:
            return 0

        try:
            failed_login_key = f"{self.failed_login_prefix}{username}"
            current_failures = self.redis_client.incr(failed_login_key)

            if current_failures == 1:
                self.redis_client.expire(failed_login_key, LOGIN_LOCKOUT_DURATION)

            logger.warning(
                f"Failed login attempt for user: {username}, count: {current_failures}"
            )
            return current_failures

        except Exception as e:
            logger.error(f"Failed to record failed login: {e}")
            return 0

    async def reset_failed_login(self, username: str) -> bool:
        if not self.redis_client:
            return False

        try:
            failed_login_key = f"{self.failed_login_prefix}{username}"
            self.redis_client.delete(failed_login_key)
            return True

        except Exception as e:
            logger.error(f"Failed to reset failed login: {e}")
            return False

    async def get_failed_login_count(self, username: str) -> int:
        if not self.redis_client:
            return 0

        try:
            failed_login_key = f"{self.failed_login_prefix}{username}"
            count = self.redis_client.get(failed_login_key)
            return int(count) if count else 0
        except Exception as e:
            logger.error(f"Failed to get failed login count: {e}")
            return 0


class UserProfileService:
    """用户资料服务"""

    def __init__(self, db: Session):
        self.db = db

    async def get_profile(self, user_id: str) -> Optional[UserProfile]:
        try:
            return await run_in_thread(
                self.db.query(UserProfile)
                .filter(UserProfile.user_id == user_id)
                .first
            )
        except Exception as e:
            logger.error(f"Failed to get profile for user {user_id}: {e}")
            return None

    async def update_profile(self, user_id: str, profile_data: dict) -> Optional[UserProfile]:
        profile = await self.get_profile(user_id)
        if not profile:
            profile = UserProfile(
                user_id=user_id,
                created_at=datetime.utcnow(),
                updated_at=datetime.utcnow(),
            )
            self.db.add(profile)

        try:
            def _update_profile():
                for field, value in profile_data.items():
                    if hasattr(profile, field) and value is not None:
                        setattr(profile, field, value)
                profile.updated_at = datetime.utcnow()
                self.db.commit()
                self.db.refresh(profile)
                return profile

            profile = await run_in_thread(_update_profile)
            logger.info(f"Profile updated for user {user_id}")
            return profile

        except Exception as e:
            self.db.rollback()
            logger.error(
                f"Failed to update profile for user {user_id}: {e}", exc_info=True
            )
            raise CustomHTTPException(status_code=500, detail="用户资料更新失败")

    async def update_avatar(self, user_id: str, avatar_url: str) -> Optional[UserProfile]:
        return await self.update_profile(user_id, {"avatar_url": avatar_url})


class AvatarStorageService:
    """头像存储服务（示例实现）"""

    def __init__(self):
        # 生产环境建议替换为云存储（如 S3 / OSS）
        self.storage_path = Path("/tmp/avatars")
        self.storage_path.mkdir(exist_ok=True)
        self.base_url = "https://cdn.example.com/avatars"

    async def save_avatar(self, user_id: str, content: bytes, content_type: str) -> str:
        timestamp = int(time.time())
        ext = mimetypes.guess_extension(content_type) or ".jpg"
        filename = f"{user_id}_{timestamp}{ext}"
        file_path = self.storage_path / filename

        try:
            img = Image.open(BytesIO(content))
            if img.mode in ("RGBA", "LA", "P"):
                background = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode == "P":
                    img = img.convert("RGBA")
                background.paste(
                    img,
                    mask=img.split()[-1] if img.mode == "RGBA" else None,
                )
                img = background

            max_size = (500, 500)
            img.thumbnail(max_size, Image.Resampling.LANCZOS)
            img.save(file_path, format="JPEG", quality=85, optimize=True)
            avatar_url = f"{self.base_url}/{filename}"
            logger.info(f"Avatar saved for user {user_id}: {filename}")
            return avatar_url

        except Exception as e:
            logger.error(f"Failed to save avatar: {e}", exc_info=True)
            raise CustomHTTPException(status_code=500, detail="头像保存失败")

    async def delete_avatar(self, avatar_url: str) -> bool:
        try:
            filename = avatar_url.split("/")[-1]
            file_path = self.storage_path / filename
            if file_path.exists():
                file_path.unlink()
                logger.info(f"Avatar deleted: {filename}")
                return True
            return False
        except Exception as e:
            logger.error(f"Failed to delete avatar: {e}")
            return False


# ============ 路由实现 ============

from backend.common.email_service import (
    send_verify_code,
    check_verify_code,
    send_welcome_email,
    send_password_reset_email as send_reset_email,
)


@router.post("/register", response_model=UserApiResponse, status_code=status.HTTP_201_CREATED)
@monitor_performance(threshold=2.0)
async def register(
    request: Request,
    user_data: UserCreateExtended,
    db: Session = Depends(get_db),
):
    """用户注册（带速率限制）"""
    await check_rate_limit(request, RATE_LIMIT_REGISTER)
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        user = await user_service.create_user(user_data)

        # 发送验证码（失败不阻塞注册）
        try:
            success, _ = send_verify_code(user.email, user.username)
            if success:
                logger.info(f"Verification code sent to {user.email}")
            else:
                logger.warning(f"Failed to send verification code to {user.email}")
        except Exception as e:
            logger.error(f"Error sending verification code: {e}")

        # 发送欢迎邮件（失败不阻塞注册）
        try:
            send_welcome_email(user.email, user.username)
            logger.info(f"Welcome email sent to {user.email}")
        except Exception as e:
            logger.warning(f"Failed to send welcome email: {e}")

        user_dict = build_user_response(user)
        return UserApiResponse(
            success=True,
            message="用户注册成功，验证码已发送到您的邮箱",
            data=UserResponse(**user_dict),
            request_id=request_id,
        )
    except ValidationError:
        # backend.common.ValidationError 交给全局异常处理
        raise
    except Exception as e:
        handle_api_error(request_id, e, "user_register")
        raise


@router.post("/verify-email", response_model=UserApiResponse)
@monitor_performance(threshold=1.0)
async def verify_email(
    request: Request,
    verify_data: VerifyEmailRequest,
    db: Session = Depends(get_db),
):
    """验证邮箱（带速率限制）"""
    await check_rate_limit(request, RATE_LIMIT_VERIFY_EMAIL)
    request_id = get_request_id(request)

    try:
        if not check_verify_code(verify_data.email, verify_data.code):
            raise ValidationError("验证码无效或已过期")

        user_service = UserService(db)
        user = await user_service.get_user_by_email(verify_data.email)
        if not user:
            raise ResourceNotFoundError("用户不存在")

        user = await user_service.verify_user_email(user.id)
        logger.info(f"Email verified successfully for user: {user.username}")

        user_dict = build_user_response(user)
        return UserApiResponse(
            success=True,
            message="邮箱验证成功",
            data=UserResponse(**user_dict),
            request_id=request_id,
        )
    except ValidationError:
        raise
    except Exception as e:
        handle_api_error(request_id, e, "verify_email")
        raise


@router.post("/resend-verification", response_model=EmptyApiResponse)
@monitor_performance(threshold=1.0)
async def resend_verification(
    request: Request,
    email: EmailStr = Query(..., description="邮箱地址"),
    db: Session = Depends(get_db),
):
    """重新发送验证码（带速率限制）"""
    await check_rate_limit(request, RATE_LIMIT_RESEND_CODE)
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        user = await user_service.get_user_by_email(email)

        if not user:
            # 防止暴露邮箱是否存在
            return EmptyApiResponse(
                success=True,
                message="如果该邮箱已注册，验证码已发送",
                data=EmptyResponse(),
                request_id=request_id,
            )

        if user.is_verified:
            return EmptyApiResponse(
                success=True,
                message="该邮箱已经完成验证",
                data=EmptyResponse(),
                request_id=request_id,
            )

        success, _ = send_verify_code(email, user.username)
        if not success:
            logger.error(f"Failed to send verification code to {email}")
            raise CustomHTTPException(
                status_code=500, detail="验证码发送失败，请稍后重试"
            )

        logger.info(f"Verification code resent to {email}")
        return EmptyApiResponse(
            success=True,
            message="验证码已重新发送",
            data=EmptyResponse(),
            request_id=request_id,
        )
    except CustomHTTPException:
        raise
    except Exception as e:
        handle_api_error(request_id, e, "resend_verification")
        raise


@router.post("/login", response_model=LoginApiResponse)
@monitor_performance(threshold=1.5)
async def login(
    request: Request,
    response: Response,
    login_data: LoginRequest,
    db: Session = Depends(get_db),
):
    """用户登录"""
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        auth_service = AuthService()

        failed_count = await auth_service.get_failed_login_count(login_data.username)
        if failed_count >= MAX_LOGIN_ATTEMPTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="尝试次数过多，请稍后再试",
            )

        user = await user_service.authenticate_user(
            login_data.username, login_data.password
        )

        if not user:
            await auth_service.record_failed_login(login_data.username)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="用户名或密码错误",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="用户账户已被禁用",
            )

        await auth_service.reset_failed_login(login_data.username)

        access_token, refresh_token, expires_in = await auth_service.create_tokens(
            user, remember_me=login_data.remember_me
        )

        is_production = getattr(settings, "environment", "development") == "production"

        response.set_cookie(
            key="access_token",
            value=access_token,
            max_age=expires_in,
            httponly=True,
            secure=is_production,
            samesite="lax",
        )
        response.set_cookie(
            key="refresh_token",
            value=refresh_token,
            max_age=30 * 24 * 60 * 60,
            httponly=True,
            secure=is_production,
            samesite="lax",
        )

        user_dict = build_user_response(user)
        logger.info(f"User logged in: {user.username} ({user.id})")

        return LoginApiResponse(
            success=True,
            message="登录成功",
            data=LoginResponse(
                access_token=access_token,
                refresh_token=refresh_token,
                token_type="bearer",
                expires_in=expires_in,
                user=user_dict,
            ),
            request_id=request_id,
        )
    except HTTPException:
        raise
    except Exception as e:
        handle_api_error(request_id, e, "user_login")
        raise


@router.post("/logout", response_model=EmptyApiResponse)
async def logout(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
):
    """用户登出"""
    request_id = get_request_id(request)

    try:
        auth_service = AuthService()
        refresh_token = request.cookies.get("refresh_token")

        if not refresh_token:
            try:
                body = await request.json()
                refresh_token = body.get("refresh_token")
            except Exception:
                refresh_token = None

        if refresh_token:
            await auth_service.revoke_refresh_token(refresh_token)

        response.delete_cookie("access_token")
        response.delete_cookie("refresh_token")

        logger.info(f"User logged out: {current_user.username} ({current_user.id})")

        return EmptyApiResponse(
            success=True,
            message="登出成功",
            data=EmptyResponse(),
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "user_logout")
        raise


@router.post("/refresh", response_model=LoginApiResponse)
async def refresh_token(
    request: Request,
    response: Response,
    refresh_data: RefreshTokenRequest,
    db: Session = Depends(get_db),
):
    """使用刷新令牌刷新访问令牌"""
    request_id = get_request_id(request)

    try:
        auth_service = AuthService()
        user_service = UserService(db)

        user_id = await auth_service.verify_refresh_token(refresh_data.refresh_token)
        if not user_id:
            raise UnauthorizedError("无效的刷新令牌")

        user = await user_service.get_user_by_id(user_id)
        if not user or not user.is_active:
            raise UnauthorizedError("用户不存在或已被禁用")

        access_token, new_refresh_token, expires_in = await auth_service.create_tokens(
            user
        )

        await auth_service.revoke_refresh_token(refresh_data.refresh_token)

        is_production = getattr(settings, "environment", "development") == "production"

        response.set_cookie(
            key="access_token",
            value=access_token,
            max_age=expires_in,
            httponly=True,
            secure=is_production,
            samesite="lax",
        )
        response.set_cookie(
            key="refresh_token",
            value=new_refresh_token,
            max_age=30 * 24 * 60 * 60,
            httponly=True,
            secure=is_production,
            samesite="lax",
        )

        user_dict = build_user_response(user)
        login_response = LoginResponse(
            access_token=access_token,
            refresh_token=new_refresh_token,
            token_type="bearer",
            expires_in=expires_in,
            user=user_dict,
        )

        return LoginApiResponse(
            success=True,
            message="令牌刷新成功",
            data=login_response,
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "refresh_token")
        raise


@router.get("/me", response_model=UserApiResponse)
async def get_current_user_info(
    request: Request,
    current_user: User = Depends(get_current_user),
):
    """获取当前用户信息"""
    request_id = get_request_id(request)

    try:
        if not current_user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED, detail="用户未认证"
            )

        user_dict = build_user_response(current_user)
        return UserApiResponse(
            success=True,
            message="用户信息获取成功",
            data=UserResponse(**user_dict),
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "get_current_user")
        raise


@router.put("/me", response_model=UserApiResponse)
async def update_current_user(
    request: Request,
    update_data: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """更新当前用户信息"""
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        user = await user_service.update_user(current_user.id, update_data)
        if not user:
            raise ResourceNotFoundError("用户不存在")

        user_dict = build_user_response(user)
        return UserApiResponse(
            success=True,
            message="用户信息更新成功",
            data=UserResponse(**user_dict),
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "update_current_user")
        raise


@router.post("/change-password", response_model=EmptyApiResponse)
async def change_password(
    request: Request,
    password_data: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """修改密码"""
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        success = await user_service.change_password(
            current_user.id,
            password_data.current_password,
            password_data.new_password,
        )
        if not success:
            raise CustomHTTPException(status_code=500, detail="密码修改失败")

        auth_service = AuthService()
        await auth_service.revoke_all_user_refresh_tokens(current_user.id)

        return EmptyApiResponse(
            success=True,
            message="密码修改成功，请重新登录",
            data=EmptyResponse(),
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "change_password")
        raise


@router.post("/forgot-password", response_model=ForgotPasswordApiResponse)
async def forgot_password(
    request: Request,
    forgot_data: ForgotPasswordRequest,
    db: Session = Depends(get_db),
):
    """忘记密码（带速率限制）"""
    await check_rate_limit(request, RATE_LIMIT_FORGOT_PASSWORD)
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        auth_service = AuthService()

        user = await user_service.get_user_by_email(forgot_data.email)

        reset_token = None
        if user:
            reset_token = await auth_service.create_password_reset_token(
                forgot_data.email
            )

            if reset_token:
                try:
                    send_reset_email(
                        to_email=forgot_data.email,
                        username=user.username,
                        reset_token=reset_token,
                    )
                    logger.info(
                        f"Password reset email sent to: {forgot_data.email}"
                    )
                except Exception as e:
                    logger.error(f"Failed to send password reset email: {e}")
            else:
                logger.error("Failed to create reset token")

        forgot_response = ForgotPasswordResponse(
            email=forgot_data.email,
            reset_token=reset_token
            if reset_token
            and getattr(settings, "environment", "production") != "production"
            else None,
        )

        return ForgotPasswordApiResponse(
            success=True,
            message="如果该邮箱已注册，重置链接已发送",
            data=forgot_response,
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "forgot_password")
        raise


@router.post("/reset-password", response_model=EmptyApiResponse)
async def reset_password(
    request: Request,
    reset_data: ResetPasswordRequest,
    db: Session = Depends(get_db),
):
    """重置密码"""
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        auth_service = AuthService()

        email = await auth_service.verify_password_reset_token(reset_data.token)
        if not email:
            raise ValidationError("无效或过期的重置令牌")

        if email.lower() != reset_data.email.lower():
            raise ValidationError("邮箱与令牌不匹配")

        user = await user_service.get_user_by_email(email)
        if not user:
            raise ResourceNotFoundError("用户不存在")

        def _reset_password():
            user.password_hash = get_password_hash(reset_data.new_password)
            user.updated_at = datetime.utcnow()
            db.commit()

        await run_in_thread(_reset_password)
        await auth_service.revoke_all_user_refresh_tokens(user.id)

        logger.info(f"Password reset successfully for user: {user.username}")

        return EmptyApiResponse(
            success=True,
            message="密码重置成功，请使用新密码登录",
            data=EmptyResponse(),
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "reset_password")
        raise


@router.get("/profile", response_model=UserProfileApiResponse)
async def get_user_profile(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """获取用户资料"""
    request_id = get_request_id(request)

    try:
        profile_service = UserProfileService(db)
        profile = await profile_service.get_profile(current_user.id)
        if not profile:
            raise ResourceNotFoundError("用户资料不存在")

        profile_response = UserProfileResponse(
            user_id=profile.user_id,
            full_name=profile.full_name,
            avatar_url=profile.avatar_url,
            bio=profile.bio,
            location=profile.location,
            website=profile.website,
            phone=profile.phone,
            company=profile.company,
            job_title=profile.job_title,
            created_at=profile.created_at,
            updated_at=profile.updated_at,
        )

        return UserProfileApiResponse(
            success=True,
            message="用户资料获取成功",
            data=profile_response,
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "get_user_profile")
        raise


@router.put("/profile", response_model=UserProfileApiResponse)
async def update_user_profile(
    request: Request,
    profile_data: UserProfileUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """更新用户资料"""
    request_id = get_request_id(request)

    try:
        profile_service = UserProfileService(db)
        profile = await profile_service.update_profile(
            current_user.id, profile_data.model_dump(exclude_unset=True)
        )
        if not profile:
            raise ResourceNotFoundError("用户资料更新失败")

        profile_response = UserProfileResponse(
            user_id=profile.user_id,
            full_name=profile.full_name,
            avatar_url=profile.avatar_url,
            bio=profile.bio,
            location=profile.location,
            website=profile.website,
            phone=profile.phone,
            company=profile.company,
            job_title=profile.job_title,
            created_at=profile.created_at,
            updated_at=profile.updated_at,
        )

        return UserProfileApiResponse(
            success=True,
            message="用户资料更新成功",
            data=profile_response,
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "update_user_profile")
        raise


@router.post("/avatar", response_model=AvatarUploadApiResponse)
async def upload_avatar(
    request: Request,
    avatar: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """上传用户头像（完整验证）"""
    request_id = get_request_id(request)

    try:
        if not avatar:
            raise ValidationError("未上传文件")

        if not avatar.content_type or avatar.content_type not in ALLOWED_AVATAR_TYPES:
            raise ValidationError(
                f"只能上传图片文件 ({', '.join(ALLOWED_AVATAR_TYPES)})"
            )

        if avatar.filename:
            file_ext = Path(avatar.filename).suffix.lower()
            if file_ext not in ALLOWED_AVATAR_EXTENSIONS:
                raise ValidationError(f"不支持的文件扩展名: {file_ext}")

        content = await avatar.read()
        if len(content) > AVATAR_MAX_SIZE:
            raise ValidationError(
                f"图片大小不能超过{AVATAR_MAX_SIZE / (1024 * 1024):.0f}MB"
            )

        is_valid, error_msg = validate_image(content)
        if not is_valid:
            raise ValidationError(error_msg)

        avatar_storage = AvatarStorageService()
        avatar_url = await avatar_storage.save_avatar(
            current_user.id, content, avatar.content_type
        )

        profile_service = UserProfileService(db)
        profile = await profile_service.update_avatar(current_user.id, avatar_url)
        if not profile:
            raise ResourceNotFoundError("用户资料更新失败")

        logger.info(f"Avatar uploaded for user: {current_user.username}")
        avatar_response = AvatarUploadResponse(avatar_url=avatar_url)

        return AvatarUploadApiResponse(
            success=True,
            message="头像上传成功",
            data=avatar_response,
            request_id=request_id,
        )
    except ValidationError:
        raise
    except Exception as e:
        handle_api_error(request_id, e, "upload_avatar")
        raise


# ============ 管理员接口 ============

@router.get("/", response_model=UserListApiResponse)
async def get_users(
    request: Request,
    pagination: PaginationParams = Depends(),
    search: Optional[str] = Query(None, description="搜索关键词"),
    role: Optional[str] = Query(None, description="角色过滤"),
    is_active: Optional[bool] = Query(None, description="激活状态过滤"),
    is_verified: Optional[bool] = Query(None, description="验证状态过滤"),
    current_user: User = Depends(get_current_user),
    _: bool = Depends(require_permissions(["users:read"])),
    db: Session = Depends(get_db),
):
    """获取用户列表（管理员）"""
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        users, total = await user_service.get_users_with_pagination(
            pagination.page,
            pagination.page_size,
            search,
            role,
            is_active,
            is_verified,
        )

        user_responses = [UserResponse(**build_user_response(u)) for u in users]
        total_pages = (total + pagination.page_size - 1) // pagination.page_size

        user_list_response = UserListResponse(
            users=user_responses,
            total=total,
            page=pagination.page,
            page_size=pagination.page_size,
            total_pages=total_pages,
        )

        return UserListApiResponse(
            success=True,
            message="用户列表获取成功",
            data=user_list_response,
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "get_users")
        raise


@router.get("/statistics", response_model=StatisticsApiResponse)
async def get_user_statistics(
    request: Request,
    current_user: User = Depends(get_current_user),
    _: bool = Depends(require_permissions(["users:read"])),
    db: Session = Depends(get_db),
):
    """获取用户统计信息（管理员）"""
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        stats = await user_service.get_user_statistics()

        statistics_response = StatisticsResponse(
            total_users=stats.get("total_users", 0),
            active_users=stats.get("active_users", 0),
            verified_users=stats.get("verified_users", 0),
            new_users_today=stats.get("new_users_today", 0),
            new_users_this_week=stats.get("new_users_this_week", 0),
            new_users_this_month=stats.get("new_users_this_month", 0),
        )

        return StatisticsApiResponse(
            success=True,
            message="用户统计信息获取成功",
            data=statistics_response,
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "get_user_statistics")
        raise


@router.get("/{user_id}", response_model=UserApiResponse)
async def get_user_by_id(
    request: Request,
    user_id: str,
    current_user: User = Depends(get_current_user),
    _: bool = Depends(require_permissions(["users:read"])),
    db: Session = Depends(get_db),
):
    """根据ID获取用户（管理员）"""
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        user = await user_service.get_user_by_id(user_id)
        if not user:
            raise ResourceNotFoundError(f"用户不存在: {user_id}")

        user_dict = build_user_response(user)
        return UserApiResponse(
            success=True,
            message="用户信息获取成功",
            data=UserResponse(**user_dict),
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "get_user_by_id")
        raise


@router.put("/{user_id}", response_model=UserApiResponse)
async def update_user(
    request: Request,
    user_id: str,
    update_data: UserUpdate,
    current_user: User = Depends(get_current_user),
    _: bool = Depends(require_permissions(["users:write"])),
    db: Session = Depends(get_db),
):
    """更新用户（管理员）"""
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        user = await user_service.update_user(user_id, update_data)
        if not user:
            raise ResourceNotFoundError(f"用户不存在: {user_id}")

        user_dict = build_user_response(user)
        return UserApiResponse(
            success=True,
            message="用户信息更新成功",
            data=UserResponse(**user_dict),
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "update_user")
        raise


@router.delete("/{user_id}", response_model=DeleteUserApiResponse)
async def delete_user(
    request: Request,
    user_id: str,
    current_user: User = Depends(get_current_user),
    _: bool = Depends(require_permissions(["users:delete"])),
    db: Session = Depends(get_db),
):
    """删除用户（管理员）"""
    request_id = get_request_id(request)

    try:
        if user_id == current_user.id:
            raise ValidationError("不能删除自己的账户")

        user_service = UserService(db)
        success = await user_service.delete_user(user_id)
        if not success:
            raise ResourceNotFoundError(f"用户不存在: {user_id}")

        delete_response = DeleteUserResponse(deleted_user_id=user_id)
        return DeleteUserApiResponse(
            success=True,
            message="用户删除成功",
            data=delete_response,
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "delete_user")
        raise


@router.put("/{user_id}/role", response_model=UserApiResponse)
async def update_user_role(
    request: Request,
    user_id: str,
    role_data: UserUpdate,  # role_data.role: str
    current_user: User = Depends(get_current_user),
    _: bool = Depends(require_permissions(["users:write"])),
    db: Session = Depends(get_db),
):
    """更新用户角色（管理员）"""
    request_id = get_request_id(request)

    try:
        if user_id == current_user.id:
            raise ValidationError("不能修改自己的角色")
        if not role_data.role:
            raise ValidationError("新角色不能为空")

        user_service = UserService(db)
        user = await user_service.update_user_role(user_id, role_data.role)
        if not user:
            raise ResourceNotFoundError(f"用户不存在: {user_id}")

        user_dict = build_user_response(user)
        return UserApiResponse(
            success=True,
            message="用户角色更新成功",
            data=UserResponse(**user_dict),
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "update_user_role")
        raise


@router.post("/{user_id}/activate", response_model=UserApiResponse)
async def activate_user(
    request: Request,
    user_id: str,
    current_user: User = Depends(get_current_user),
    _: bool = Depends(require_permissions(["users:write"])),
    db: Session = Depends(get_db),
):
    """激活用户（管理员）"""
    request_id = get_request_id(request)

    try:
        user_service = UserService(db)
        user = await user_service.update_user(user_id, UserUpdate(is_active=True))
        if not user:
            raise ResourceNotFoundError(f"用户不存在: {user_id}")

        logger.info(
            f"User activated: {user.username} ({user.id}) by {current_user.username}"
        )

        user_dict = build_user_response(user)
        return UserApiResponse(
            success=True,
            message="用户激活成功",
            data=UserResponse(**user_dict),
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "activate_user")
        raise


@router.post("/{user_id}/deactivate", response_model=UserApiResponse)
async def deactivate_user(
    request: Request,
    user_id: str,
    current_user: User = Depends(get_current_user),
    _: bool = Depends(require_permissions(["users:write"])),
    db: Session = Depends(get_db),
):
    """禁用用户（管理员）"""
    request_id = get_request_id(request)

    try:
        if user_id == current_user.id:
            raise ValidationError("不能禁用自己的账户")

        user_service = UserService(db)
        auth_service = AuthService()

        user = await user_service.update_user(user_id, UserUpdate(is_active=False))
        if not user:
            raise ResourceNotFoundError(f"用户不存在: {user_id}")

        await auth_service.revoke_all_user_refresh_tokens(user_id)

        logger.info(
            f"User deactivated: {user.username} ({user.id}) by {current_user.username}"
        )

        user_dict = build_user_response(user)
        return UserApiResponse(
            success=True,
            message="用户禁用成功",
            data=UserResponse(**user_dict),
            request_id=request_id,
        )
    except Exception as e:
        handle_api_error(request_id, e, "deactivate_user")
        raise


# ============ 模块初始化 ============

_initialization_done = False


async def init_users_module(app):
    """初始化用户模块，创建默认管理员用户"""
    global _initialization_done

    if _initialization_done:
        logger.info("Users module already initialized, skipping...")
        return

    logger.info("🚀 Initializing Users Service Module...")

    @app.on_event("startup")
    async def startup_event():
        logger.info("👥 Users Service starting up...")
        try:
            await create_default_admin_user()
            logger.info("✅ Users Service initialization completed")
        except Exception as e:
            logger.error(
                f"❌ Users Service initialization failed: {e}", exc_info=True
            )

    async def create_default_admin_user():
        db = None
        try:
            db = SessionLocal()
            user_service = UserService(db)

            admin_user = await user_service.get_user_by_username("admin")
            if not admin_user:
                admin_data = UserCreateExtended(
                    username="admin",
                    email="admin@datapulse.com",
                    password="Admin@123456",
                    role="admin",
                )
                admin_user = await user_service.create_user(admin_data)
                admin_user.is_verified = True
                db.commit()

                logger.info("✅ Default admin user created successfully")
                logger.warning(
                    "⚠️  Please change the default admin password immediately!"
                )
            else:
                logger.info("✅ Default admin user already exists")
        except Exception as e:
            logger.error(
                f"Failed to create default admin user: {e}", exc_info=True
            )
            if db:
                db.rollback()
        finally:
            if db:
                db.close()

    _initialization_done = True


__all__ = ["router", "init_users_module", "UserService", "AuthService", "UserProfileService"]