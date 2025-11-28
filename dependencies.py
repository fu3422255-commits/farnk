from fastapi import Depends, Request, Query
from sqlalchemy.orm import Session
from typing import List, Optional

# 修正导入路径
from .database import get_db
from .security import get_current_user, require_permissions
from .models import User
from .utils import get_request_id, paginate_results


# 数据库依赖
def get_database() -> Session:
    """获取数据库会话依赖"""
    return Depends(get_db)


# 认证依赖
def get_current_user_dependency() -> User:
    """获取当前用户依赖"""
    return Depends(get_current_user)


def require_permissions_dependency(permissions: List[str]):
    """权限检查依赖"""
    return Depends(require_permissions(permissions))


# 分页依赖
class PaginationParams:
    """分页参数依赖"""

    def __init__(
            self,
            page: int = Query(1, ge=1, description="页码"),
            page_size: int = Query(20, ge=1, le=100, description="每页数量")
    ):
        self.page = page
        self.page_size = page_size
        self.offset = (page - 1) * page_size


def get_pagination_params() -> PaginationParams:
    """获取分页参数依赖"""
    return Depends(PaginationParams)


# 请求ID依赖
def get_request_id_dependency(request: Request) -> str:
    """获取请求ID依赖"""
    return get_request_id(request)


# 性能监控依赖
def monitor_performance_dependency(threshold: float = 5.0):
    """性能监控依赖"""
    from .utils import monitor_performance
    return monitor_performance(threshold)


# 缓存依赖
def cache_dependency(expire_time: int = 3600):
    """缓存依赖"""
    from .redis_client import get_redis
    return get_redis()
