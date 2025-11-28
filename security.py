"""
安全和认证模块 - 统一使用 bcrypt
"""
import logging
import bcrypt
from datetime import datetime, timedelta
from typing import List, Optional, Set
from jose import JWTError, jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db
from .models import User

logger = logging.getLogger(__name__)

# HTTP Bearer认证
security = HTTPBearer()


def hash_password(password: str) -> str:
    """密码哈希 - 使用原生 bcrypt"""
    try:
        # 确保密码是字符串
        if isinstance(password, bytes):
            password = password.decode('utf-8')

        # 限制密码长度
        if len(password) > 60:
            logger.warning(f"Password too long, truncating to 60 chars")
            password = password[:60]

        if not password:
            raise ValueError("Password cannot be empty")

        # 编码为字节
        password_bytes = password.encode('utf-8')

        # 确保字节长度
        if len(password_bytes) > 72:
            password_bytes = password_bytes[:72]

        # 生成哈希
        salt = bcrypt.gensalt(rounds=12)
        hashed = bcrypt.hashpw(password_bytes, salt)

        return hashed.decode('utf-8')

    except Exception as e:
        logger.error(f"Password hashing failed: {e}", exc_info=True)
        raise ValueError(f"Failed to hash password: {str(e)}")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """验证密码 - 使用原生 bcrypt"""
    try:
        if isinstance(plain_password, bytes):
            plain_password = plain_password.decode('utf-8')

        if len(plain_password) > 60:
            plain_password = plain_password[:60]

        password_bytes = plain_password.encode('utf-8')

        if len(password_bytes) > 72:
            password_bytes = password_bytes[:72]

        if isinstance(hashed_password, str):
            hashed_password = hashed_password.encode('utf-8')

        return bcrypt.checkpw(password_bytes, hashed_password)

    except Exception as e:
        logger.error(f"Password verification failed: {e}", exc_info=True)
        return False


# JWT 函数保持不变...
def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """创建JWT访问令牌"""
    to_encode = data.copy()

    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=settings.access_token_expire_minutes)

    to_encode.update({
        "exp": expire,
        "iat": datetime.utcnow(),
        "type": "access"
    })

    encoded_jwt = jwt.encode(
        to_encode,
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm
    )
    return encoded_jwt


def decode_token(token: str) -> dict:
    """解码JWT令牌"""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm]
        )
        return payload
    except JWTError as e:
        logger.warning(f"JWT decode error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的认证令牌",
            headers={"WWW-Authenticate": "Bearer"},
        )


# ✅ 添加 verify_token 函数
def verify_token(token: str) -> Optional[dict]:
    """验证令牌 - 兼容函数"""
    try:
        return decode_token(token)
    except HTTPException:
        return None


async def get_current_user(
        credentials: HTTPAuthorizationCredentials = Depends(security),
        db: Session = Depends(get_db)
) -> User:
    """获取当前认证用户"""
    token = credentials.credentials

    try:
        payload = decode_token(token)
        username: str = payload.get("sub")
        if username is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="无效的认证令牌",
            )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Token validation error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="认证令牌验证失败",
        )

    user = db.query(User).filter(User.username == username).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户不存在",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户已被禁用",
        )

    return user


def get_user_permissions(username: str, db: Session) -> Set[str]:
    """获取用户权限集合"""
    try:
        from .models import UserRoleAssociation, Role

        permissions = set()
        user_roles = (
            db.query(Role.permissions)
            .join(UserRoleAssociation, UserRoleAssociation.role_id == Role.id)
            .join(User, User.id == UserRoleAssociation.user_id)
            .filter(User.username == username)
            .all()
        )

        for role_perms in user_roles:
            if role_perms and isinstance(role_perms[0], list):
                permissions.update(role_perms[0])

        return permissions

    except Exception as e:
        logger.error(f"Error getting user permissions: {e}")
        return set()


def require_permissions(required_permissions: List[str]):
    """权限检查依赖"""

    def dependency(
            current_user: User = Depends(get_current_user),
            db: Session = Depends(get_db)
    ):
        user_permissions = get_user_permissions(current_user.username, db)

        for perm in required_permissions:
            if perm not in user_permissions:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"权限不足: {perm}",
                )

        return True

    return dependency


def create_password_reset_token(email: str) -> str:
    """创建密码重置令牌"""
    expire = datetime.utcnow() + timedelta(hours=1)
    to_encode = {
        "sub": email,
        "exp": expire,
        "type": "password_reset"
    }

    return jwt.encode(
        to_encode,
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm
    )


# security.py - 添加 Refresh Token 支持

def create_refresh_token(data: dict) -> str:
    """创建 Refresh Token"""
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(days=settings.refresh_token_expire_days)

    to_encode.update({
        "exp": expire,
        "iat": datetime.utcnow(),
        "type": "refresh"
    })

    return jwt.encode(
        to_encode,
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm
    )


def refresh_access_token(refresh_token: str, db: Session) -> dict:
    """
    使用 Refresh Token 刷新 Access Token

    Args:
        refresh_token: Refresh Token
        db: 数据库会话

    Returns:
        包含新 access_token 的字典

    Raises:
        HTTPException: 如果 refresh_token 无效
    """
    try:
        payload = jwt.decode(
            refresh_token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm]
        )

        # 验证 token 类型
        if payload.get("type") != "refresh":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type"
            )

        username: str = payload.get("sub")
        if not username:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token payload"
            )

        # 验证用户
        user = db.query(User).filter(User.username == username).first()
        if not user or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found or inactive"
            )

        # 创建新的 access token
        access_token = create_access_token(
            data={"sub": username, "user_id": user.id}
        )

        return {
            "access_token": access_token,
            "token_type": "bearer",
            "expires_in": settings.access_token_expire_minutes * 60
        }

    except JWTError as e:
        logger.warning(f"Refresh token decode error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token"
        )


# 登录时返回两个 token
def login_user(username: str, password: str, db: Session, remember_me: bool = False) -> dict:
    """
    用户登录

    Args:
        username: 用户名
        password: 密码
        db: 数据库会话
        remember_me: 是否记住登录状态

    Returns:
        包含 access_token 和 refresh_token 的字典
    """
    # 验证用户
    user = db.query(User).filter(User.username == username).first()
    if not user or not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误"
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户已被禁用"
        )

    # 创建 tokens
    token_data = {"sub": username, "user_id": user.id}

    access_token = create_access_token(token_data)

    # Remember me 影响 refresh token 的过期时间
    if remember_me:
        refresh_token = create_refresh_token(token_data)
    else:
        # 短期 refresh token（如 1 天）
        refresh_token = jwt.encode(
            {
                **token_data,
                "exp": datetime.utcnow() + timedelta(days=1),
                "type": "refresh"
            },
            settings.jwt_secret,
            algorithm=settings.jwt_algorithm
        )

    # 更新最后登录时间
    user.last_login = datetime.utcnow()
    db.commit()

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_expire_minutes * 60
    }

def verify_password_reset_token(token: str) -> Optional[str]:
    """验证密码重置令牌"""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm]
        )

        if payload.get("type") != "password_reset":
            return None

        email: str = payload.get("sub")
        return email

    except JWTError:
        return None


# ✅ 添加 __all__ 导出列表
__all__ = [
    'hash_password',
    'verify_password',
    'create_access_token',
    'create_refresh_token',
    'decode_token',  # 已有的
    'verify_token',   # ✅ 添加这行
    'refresh_access_token',
    'login_user',
    'get_current_user',
    'require_permissions',
    'get_user_permissions',
    'create_password_reset_token',
    'verify_password_reset_token',
    'security'
]
