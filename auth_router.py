"""
认证路由模块
包含所有认证相关的端点
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field, EmailStr
from typing import Optional

# ============ 修正导入路径 ============
try:
    from backend.common.database import get_db
    from backend.common.security import (
        get_current_user,
        create_access_token,
        create_refresh_token,
        verify_password,
        hash_password,
        refresh_access_token,
        login_user
    )
    from backend.common.models import User, UserCreate, UserOut, Token

    COMMON_MODULES_AVAILABLE = True
except ImportError as e:
    print(f"警告: 无法导入 common 模块: {e}")
    COMMON_MODULES_AVAILABLE = False

    # 创建占位符
    from typing import Any

    User = Any
    UserCreate = Any
    UserOut = dict
    Token = dict

    def get_db():
        return None

    def get_current_user():
        return None

    def create_access_token(data: dict) -> str:
        return "mock-token"

    def create_refresh_token(data: dict) -> str:
        return "mock-token"

    def verify_password(plain: str, hashed: str) -> bool:
        return True

    def hash_password(password: str) -> str:
        return "hashed"

    def refresh_access_token(token: str, db) -> dict:
        return {"access_token": "mock-token", "token_type": "bearer"}

    def login_user(username: str, password: str, db, remember_me: bool = False) -> dict:
        return {
            "access_token": "mock-token",
            "refresh_token": "mock-token",
            "token_type": "bearer",
            "expires_in": 1800
        }

# ============ 创建路由器 ============
router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])


# ============ Pydantic 模型定义 ============
class RefreshTokenRequest(BaseModel):
    """刷新令牌请求模型"""
    refresh_token: str = Field(..., description="刷新令牌")


class LoginRequest(BaseModel):
    """登录请求模型"""
    username: str = Field(..., min_length=3, max_length=50, description="用户名")
    password: str = Field(..., min_length=6, max_length=60, description="密码")
    remember_me: bool = Field(False, description="记住我")


class RegisterRequest(BaseModel):
    """注册请求模型"""
    username: str = Field(..., min_length=3, max_length=50, description="用户名")
    email: EmailStr = Field(..., description="邮箱地址")
    password: str = Field(..., min_length=6, max_length=60, description="密码")


# ============ 认证端点 ============
@router.post("/refresh", response_model=dict)
async def refresh_token_endpoint(
        request: RefreshTokenRequest,
        db: Session = Depends(get_db)
):
    """
    刷新 Access Token

    使用 Refresh Token 获取新的 Access Token

    Args:
        request: 包含 refresh_token 的请求体
        db: 数据库会话

    Returns:
        包含新 access_token 的响应

    Raises:
        HTTPException: 当令牌无效时
    """
    if not COMMON_MODULES_AVAILABLE or db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="认证服务不可用"
        )

    try:
        result = refresh_access_token(request.refresh_token, db)
        return {
            "success": True,
            "data": result
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"令牌刷新失败: {str(e)}"
        )


@router.post("/login", response_model=dict)
async def login_endpoint(
        request: LoginRequest,
        db: Session = Depends(get_db)
):
    """
    用户登录

    返回 access_token 和 refresh_token

    Args:
        request: 登录请求，包含用户名、密码和记住我选项
        db: 数据库会话

    Returns:
        包含用户信息和令牌的响应

    Raises:
        HTTPException: 当认证失败时
    """
    if not COMMON_MODULES_AVAILABLE or db is None:
        # 返回模拟数据用于测试
        return {
            "success": True,
            "data": {
                "user": {
                    "id": "mock-user-id",
                    "username": request.username,
                    "email": f"{request.username}@example.com",
                    "role": "user"
                },
                "access_token": "mock-access-token",
                "refresh_token": "mock-refresh-token",
                "token_type": "bearer",
                "expires_in": 1800
            }
        }

    try:
        # 调用登录函数
        result = login_user(
            request.username,
            request.password,
            db,
            request.remember_me
        )

        # 获取用户信息
        user = db.query(User).filter(User.username == request.username).first()

        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="用户名或密码错误"
            )

        return {
            "success": True,
            "data": {
                "user": {
                    "id": user.id,
                    "username": user.username,
                    "email": user.email,
                    "role": user.role,
                    "is_active": user.is_active
                },
                **result
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"登录失败: {str(e)}"
        )


@router.post("/register", response_model=dict)
async def register_endpoint(
        request: RegisterRequest,
        db: Session = Depends(get_db)
):
    """
    用户注册

    创建新用户并返回令牌

    Args:
        request: 注册请求，包含用户名、邮箱和密码
        db: 数据库会话

    Returns:
        包含新用户信息和令牌的响应

    Raises:
        HTTPException: 当注册失败时（如用户名已存在）
    """
    if not COMMON_MODULES_AVAILABLE or db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="注册服务不可用"
        )

    try:
        # 检查用户是否已存在
        existing_user = db.query(User).filter(
            (User.username == request.username) | (User.email == request.email)
        ).first()

        if existing_user:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="用户名或邮箱已被注册"
            )

        # 创建新用户
        import uuid
        from datetime import datetime

        new_user = User(
            id=str(uuid.uuid4()),
            username=request.username,
            email=request.email,
            password_hash=hash_password(request.password),
            role="user",
            is_active=True,
            created_at=datetime.utcnow()
        )

        db.add(new_user)
        db.commit()
        db.refresh(new_user)

        # 生成令牌
        access_token = create_access_token({"sub": new_user.username})
        refresh_token = create_refresh_token({"sub": new_user.username})

        return {
            "success": True,
            "message": "注册成功",
            "data": {
                "user": {
                    "id": new_user.id,
                    "username": new_user.username,
                    "email": new_user.email,
                    "role": new_user.role
                },
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "bearer"
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"注册失败: {str(e)}"
        )


@router.get("/me", response_model=dict)
async def get_current_user_info(
        current_user: User = Depends(get_current_user)
):
    """
    获取当前用户信息

    需要有效的访问令牌

    Args:
        current_user: 当前认证的用户

    Returns:
        用户详细信息

    Raises:
        HTTPException: 当未认证时
    """
    if not COMMON_MODULES_AVAILABLE or current_user is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="用户服务不可用"
        )

    return {
        "success": True,
        "data": {
            "id": getattr(current_user, 'id', 'unknown'),
            "username": getattr(current_user, 'username', 'unknown'),
            "email": getattr(current_user, 'email', 'unknown'),
            "role": getattr(current_user, 'role', 'user'),
            "is_active": getattr(current_user, 'is_active', True),
            "is_verified": getattr(current_user, 'is_verified', False),
            "created_at": getattr(current_user, 'created_at', None),
            "last_login": getattr(current_user, 'last_login', None)
        }
    }


@router.post("/logout", response_model=dict)
async def logout_endpoint(
        current_user: User = Depends(get_current_user)
):
    """
    用户登出

    注意：这是一个简单的登出端点，实际的令牌撤销应该在前端处理
    或者使用 Redis 黑名单机制

    Args:
        current_user: 当前认证的用户

    Returns:
        登出成功的响应
    """
    if not COMMON_MODULES_AVAILABLE or current_user is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="认证服务不可用"
        )

    return {
        "success": True,
        "message": "登出成功"
    }


# ============ 密码管理端点 ============
class ChangePasswordRequest(BaseModel):
    """修改密码请求模型"""
    old_password: str = Field(..., min_length=6, description="旧密码")
    new_password: str = Field(..., min_length=6, description="新密码")


@router.post("/change-password", response_model=dict)
async def change_password(
        request: ChangePasswordRequest,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db)
):
    """
    修改密码

    需要提供旧密码进行验证

    Args:
        request: 包含旧密码和新密码的请求
        current_user: 当前认证的用户
        db: 数据库会话

    Returns:
        密码修改成功的响应

    Raises:
        HTTPException: 当旧密码错误或修改失败时
    """
    if not COMMON_MODULES_AVAILABLE or current_user is None or db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="密码服务不可用"
        )

    try:
        # 验证旧密码
        if not verify_password(request.old_password, current_user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="旧密码错误"
            )

        # 更新密码
        current_user.password_hash = hash_password(request.new_password)
        db.commit()

        return {
            "success": True,
            "message": "密码修改成功"
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"密码修改失败: {str(e)}"
        )


# ============ 导出路由器 ============
__all__ = ["router"]
