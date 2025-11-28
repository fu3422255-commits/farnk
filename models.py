"""
后端通用数据模型 - 修复版本
包含所有 ORM 和 Pydantic 模型定义
✅ 修复了 TimeoutError 重复继承问题
✅ 修复了时间导入冲突和ID生成问题
✅ 添加了 UserRole 模型
"""

import uuid
from datetime import datetime
from typing import List, Dict, Any, Optional, Any as AnyType

from pydantic import BaseModel, Field, EmailStr, field_validator
from sqlalchemy import (
    Column,
    String,
    Boolean,
    DateTime,
    Integer,
    ForeignKey,
    JSON,
    Text,
    Table,
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

# ============ SQLAlchemy Base ============

Base = declarative_base()

# ============ 关联表 ============

user_role_association = Table(
    'user_role_association',
    Base.metadata,
    Column('user_id', String(50), ForeignKey('users.id')),
    Column('role_id', String(50), ForeignKey('roles.id')),
)

# ============ ORM 模型 (SQLAlchemy) ============


class User(Base):
    """用户模型"""
    __tablename__ = "users"

    id = Column(String(50), primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    username = Column(String(50), unique=True, index=True, nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), default="user", nullable=False)
    is_active = Column(Boolean, default=True)
    is_superuser = Column(Boolean, default=False)
    is_verified = Column(Boolean, default=False)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())
    last_login = Column(DateTime, nullable=True)
    permissions = Column(JSON, default=list)

    # 关系
    profile = relationship("UserProfile", back_populates="user", uselist=False)
    roles = relationship("Role", secondary=user_role_association, back_populates="users")
    user_roles = relationship("UserRole", back_populates="user")  # ✅ 添加这行


class UserProfile(Base):
    """用户资料模型"""
    __tablename__ = "user_profiles"

    id = Column(String(50), primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(50), ForeignKey("users.id"), unique=True, nullable=False)
    full_name = Column(String(100), nullable=True)
    avatar_url = Column(String(500), nullable=True)
    bio = Column(Text, nullable=True)
    location = Column(String(100), nullable=True)
    website = Column(String(500), nullable=True)
    phone = Column(String(20), nullable=True)
    company = Column(String(100), nullable=True)
    job_title = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    # 关系
    user = relationship("User", back_populates="profile")


class Role(Base):
    """角色模型"""
    __tablename__ = "roles"

    id = Column(String(50), primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(50), unique=True, nullable=False)
    description = Column(String(255), nullable=True)
    permissions = Column(JSON, default=list)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=func.now())
    updated_at = Column(DateTime, default=func.now(), onupdate=func.now())

    # 关系
    users = relationship("User", secondary=user_role_association, back_populates="roles")
    role_users = relationship("UserRole", back_populates="role")  # ✅ 添加这行


class Permission(Base):
    """权限模型"""
    __tablename__ = "permissions"

    id = Column(String(50), primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(100), unique=True, nullable=False)
    resource = Column(String(50), nullable=False)
    action = Column(String(50), nullable=False)
    description = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=func.now())


# ✅ 新增：UserRole ORM 模型
class UserRole(Base):
    """用户角色关联模型"""
    __tablename__ = "user_roles"

    id = Column(String(50), primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(50), ForeignKey("users.id"), nullable=False)
    role_id = Column(String(50), ForeignKey("roles.id"), nullable=False)
    assigned_at = Column(DateTime, default=func.now())
    assigned_by = Column(String(50), nullable=True)
    is_active = Column(Boolean, default=True)
    expires_at = Column(DateTime, nullable=True)

    # 关系
    user = relationship("User", back_populates="user_roles")
    role = relationship("Role", back_populates="role_users")


# 兼容性别名
UserRoleAssociation = user_role_association

# ============ Pydantic 模型 ============


class Token(BaseModel):
    """令牌模型"""
    access_token: str
    token_type: str = "bearer"
    expires_in: Optional[int] = None
    refresh_token: Optional[str] = None


class TokenPayload(BaseModel):
    """令牌载荷模型"""
    sub: str  # subject (username)
    exp: Optional[datetime] = None  # expiration time
    iat: Optional[datetime] = None  # issued at
    user_id: Optional[str] = None
    role: Optional[str] = None


# ============ 用户相关 Pydantic 模型 ============


class UserBase(BaseModel):
    """用户基础模型"""
    username: str = Field(..., min_length=3, max_length=50)
    email: EmailStr

    @field_validator('username')
    @classmethod
    def validate_username(cls, v: str) -> str:
        if not v.isalnum() and '_' not in v:
            raise ValueError('用户名只能包含字母、数字和下划线')
        return v


class UserCreate(UserBase):
    """用户创建模型"""
    password: str = Field(..., min_length=6, max_length=60)


class UserUpdate(BaseModel):
    """用户更新模型"""
    username: Optional[str] = Field(None, min_length=3, max_length=50)
    email: Optional[EmailStr] = None
    password: Optional[str] = Field(None, min_length=6, max_length=60)
    is_active: Optional[bool] = None
    role: Optional[str] = None


class UserOut(BaseModel):
    """用户输出模型"""
    id: str
    username: str
    email: str
    role: str
    is_active: bool
    is_superuser: bool
    is_verified: bool
    created_at: datetime
    last_login: Optional[datetime] = None

    class Config:
        from_attributes = True


# ============ 角色相关 Pydantic 模型 ============


class RoleBase(BaseModel):
    """角色基础模型"""
    name: str = Field(..., min_length=2, max_length=50)
    description: Optional[str] = Field(None, max_length=255)
    permissions: List[str] = Field(default_factory=list)


class RoleCreate(RoleBase):
    """角色创建模型"""
    pass


class RoleUpdate(BaseModel):
    """角色更新模型"""
    name: Optional[str] = Field(None, min_length=2, max_length=50)
    description: Optional[str] = Field(None, max_length=255)
    permissions: Optional[List[str]] = None
    is_active: Optional[bool] = None


class RoleOut(BaseModel):
    """角色输出模型"""
    id: str
    name: str
    description: Optional[str] = None
    permissions: List[str]
    is_active: bool
    created_at: datetime

    class Config:
        from_attributes = True


# ============ 权限相关 Pydantic 模型 ============


class PermissionBase(BaseModel):
    """权限基础模型"""
    name: str
    resource: str
    action: str
    description: Optional[str] = None


class PermissionOut(BaseModel):
    """权限输出模型"""
    id: str
    name: str
    resource: str
    action: str
    description: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True


# ============ UserRole 相关 Pydantic 模型 ============


class UserRoleBase(BaseModel):
    """用户角色关联基础模型"""
    user_id: str
    role_id: str
    assigned_by: Optional[str] = None
    is_active: bool = True
    expires_at: Optional[datetime] = None


class UserRoleCreate(UserRoleBase):
    """用户角色关联创建模型"""
    pass


class UserRoleUpdate(BaseModel):
    """用户角色关联更新模型"""
    is_active: Optional[bool] = None
    expires_at: Optional[datetime] = None


class UserRoleOut(BaseModel):
    """用户角色关联输出模型"""
    id: str
    user_id: str
    role_id: str
    assigned_at: datetime
    assigned_by: Optional[str] = None
    is_active: bool
    expires_at: Optional[datetime] = None

    class Config:
        from_attributes = True


# ============ 邮件验证模型 ============


class EmailVerificationRequest(BaseModel):
    """邮件验证请求模型"""
    email: EmailStr


class EmailVerificationVerify(BaseModel):
    """邮件验证确认模型"""
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6)


# ============ 密码重置模型 ============


class PasswordResetRequest(BaseModel):
    """密码重置请求模型"""
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    """密码重置确认模型"""
    email: EmailStr
    code: str = Field(..., min_length=6, max_length=6)
    new_password: str = Field(..., min_length=6, max_length=60)


# ============ API 响应模型 ============


class ApiResponse(BaseModel):
    """API统一响应模型"""

    success: bool = Field(..., description="请求是否成功")
    message: str = Field(..., description="响应消息")
    data: Optional[AnyType] = Field(None, description="响应数据")  # 放宽为 Any
    error: Optional[str] = Field(None, description="错误详情")
    request_id: Optional[str] = Field(None, description="请求ID")
    timestamp: datetime = Field(default_factory=datetime.utcnow, description="响应时间")


# 在类定义之后挂载辅助构造方法，避免与字段名冲突（Pydantic v2 兼容）

def _api_success(
    cls,
    message: str = "操作成功",
    data: Optional[AnyType] = None,
    request_id: Optional[str] = None,
):
    """创建成功响应"""
    return cls(
        success=True,
        message=message,
        data=data,
        request_id=request_id,
    )


def _api_error(
    cls,
    message: str = "操作失败",
    error: Optional[str] = None,
    request_id: Optional[str] = None,
):
    """创建错误响应"""
    return cls(
        success=False,
        message=message,
        error=error or message,
        request_id=request_id,
    )


def _api_created(
    cls,
    message: str = "创建成功",
    data: Optional[AnyType] = None,
    request_id: Optional[str] = None,
):
    """资源创建成功响应"""
    return _api_success(cls, message=message, data=data, request_id=request_id)


def _api_updated(
    cls,
    message: str = "更新成功",
    data: Optional[AnyType] = None,
    request_id: Optional[str] = None,
):
    """资源更新成功响应"""
    return _api_success(cls, message=message, data=data, request_id=request_id)


def _api_deleted(
    cls,
    message: str = "删除成功",
    data: Optional[AnyType] = None,
    request_id: Optional[str] = None,
):
    """资源删除成功响应"""
    return _api_success(cls, message=message, data=data, request_id=request_id)


# 挂载为类方法（保持对外接口不变：ApiResponse.success / ApiResponse.error 等）
ApiResponse.success = classmethod(_api_success)
ApiResponse.error = classmethod(_api_error)
ApiResponse.created = classmethod(_api_created)
ApiResponse.updated = classmethod(_api_updated)
ApiResponse.deleted = classmethod(_api_deleted)


class HealthCheckResponse(BaseModel):
    """健康检查响应模型"""
    status: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    version: str
    database: str
    redis: str
    services: Dict[str, str] = Field(default_factory=dict)


class PaginatedResponse(BaseModel):
    """分页响应模型"""
    items: List[AnyType]
    total: int
    page: int
    page_size: int
    pages: int


# ============ 业务模型 ============


class VisualizationRequest(BaseModel):
    """可视化请求模型"""
    chart_type: str = Field(..., description="图表类型")
    data_source: str = Field(..., description="数据源")
    filters: Optional[Dict[str, AnyType]] = Field(None, description="过滤条件")
    dimensions: List[str] = Field(..., description="维度列表")
    metrics: List[str] = Field(..., description="指标列表")
    date_range: Optional[Dict[str, str]] = Field(None, description="日期范围")


class PaginationParams(BaseModel):
    """分页参数模型"""
    page: int = Field(1, ge=1, description="页码")
    page_size: int = Field(20, ge=1, le=100, description="每页数量")


class FunnelRequest(BaseModel):
    """漏斗分析请求模型"""
    # 事件表和字段配置
    table: Optional[str] = Field(None, description="事件表名")
    table_name: Optional[str] = Field(None, description="兼容字段：表名")
    event_col: Optional[str] = Field(None, description="事件字段名")
    user_col: Optional[str] = Field(None, description="用户ID字段名")
    date_col: Optional[str] = Field(None, description="日期/时间字段名")

    steps: List[str] = Field(..., description="漏斗步骤")

    # 日期范围：支持原有 date_range，也支持 start_date / end_date
    date_range: Optional[Dict[str, str]] = Field(
        None,
        description="日期范围，形如 {'start': 'YYYY-MM-DD', 'end': 'YYYY-MM-DD'}"
    )
    start_date: Optional[str] = Field(
        None, description="开始日期 YYYY-MM-DD（可选）"
    )
    end_date: Optional[str] = Field(
        None, description="结束日期 YYYY-MM-DD（可选）"
    )

    filters: Optional[Dict[str, AnyType]] = Field(
        None, description="过滤条件"
    )
    group_by: Optional[str] = Field(None, description="分组字段")


class FinancialReportRequest(BaseModel):
    """财务报表请求模型"""
    report_type: str = Field(..., description="报表类型")
    period: str = Field(..., description="报表周期")
    metrics: List[str] = Field(..., description="指标列表")
    filters: Optional[Dict[str, AnyType]] = Field(None, description="过滤条件")
    comparison: Optional[bool] = Field(False, description="是否对比")


# ============ 模型转换工具 ============


def user_orm_to_pydantic(user: User) -> UserOut:
    """将 ORM User 模型转换为 Pydantic UserOut 模型"""
    return UserOut(
        id=user.id,
        username=user.username,
        email=user.email,
        role=user.role,
        is_active=user.is_active,
        is_superuser=user.is_superuser,
        is_verified=user.is_verified,
        created_at=user.created_at,
        last_login=user.last_login,
    )


def role_orm_to_pydantic(role: Role) -> RoleOut:
    """将 ORM Role 模型转换为 Pydantic RoleOut 模型"""
    return RoleOut(
        id=role.id,
        name=role.name,
        description=role.description,
        permissions=role.permissions or [],
        is_active=role.is_active,
        created_at=role.created_at,
    )


def permission_orm_to_pydantic(permission: Permission) -> PermissionOut:
    """将 ORM Permission 模型转换为 Pydantic PermissionOut 模型"""
    return PermissionOut(
        id=permission.id,
        name=permission.name,
        resource=permission.resource,
        action=permission.action,
        description=permission.description,
        created_at=permission.created_at,
    )


# ✅ 新增：UserRole 转换函数
def user_role_orm_to_pydantic(user_role: UserRole) -> UserRoleOut:
    """将 ORM UserRole 模型转换为 Pydantic UserRoleOut 模型"""
    return UserRoleOut(
        id=user_role.id,
        user_id=user_role.user_id,
        role_id=user_role.role_id,
        assigned_at=user_role.assigned_at,
        assigned_by=user_role.assigned_by,
        is_active=user_role.is_active,
        expires_at=user_role.expires_at,
    )


# ============ 导出所有模型 ============

__all__ = [
    # Base
    "Base",

    # ORM 模型
    "User",
    "UserProfile",
    "Role",
    "Permission",
    "UserRoleAssociation",
    "UserRole",

    # Pydantic 模型 - 认证和授权
    "Token",
    "TokenPayload",
    "UserBase",
    "UserCreate",
    "UserUpdate",
    "UserOut",
    "RoleBase",
    "RoleCreate",
    "RoleUpdate",
    "RoleOut",
    "PermissionBase",
    "PermissionOut",

    # Pydantic 模型 - UserRole
    "UserRoleBase",
    "UserRoleCreate",
    "UserRoleUpdate",
    "UserRoleOut",

    # Pydantic 模型 - 邮件和密码
    "EmailVerificationRequest",
    "EmailVerificationVerify",
    "PasswordResetRequest",
    "PasswordResetConfirm",

    # Pydantic 模型 - API 响应
    "ApiResponse",
    "HealthCheckResponse",
    "PaginatedResponse",

    # Pydantic 模型 - 业务
    "VisualizationRequest",
    "PaginationParams",
    "FunnelRequest",
    "FinancialReportRequest",

    # 转换工具
    "user_orm_to_pydantic",
    "role_orm_to_pydantic",
    "permission_orm_to_pydantic",
    "user_role_orm_to_pydantic",
]