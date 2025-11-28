"""
工具函数模块 - 完整修复版本
包含性能监控、SQL安全、数据验证等工具函数
"""

import time
import logging
import uuid
import re
import datetime as dt
from functools import wraps
from typing import Any, Callable, List, Dict, Optional, Union

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.sql.elements import TextClause
from sqlalchemy.orm import Session
from sqlalchemy.sql import quoted_name

# 导入配置和异常
from .config import settings
from .exceptions import ValidationError, CustomHTTPException, handle_api_error

logger = logging.getLogger(__name__)


# ============ 请求工具函数 ============

def get_request_id(request: Request) -> str:
    """获取或生成请求ID"""
    if hasattr(request.state, 'request_id'):
        return request.state.request_id
    return str(uuid.uuid4())


# ============ 性能监控 ============

def monitor_performance(threshold: float = None):
    """
    性能监控装饰器

    Args:
        threshold: 性能阈值（秒），超过此时间会记录警告
    """
    if threshold is None:
        threshold = settings.performance_threshold

    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            start_time = time.time()
            request_id = kwargs.get('request_id', 'unknown')

            try:
                result = await func(*args, **kwargs)
                duration = time.time() - start_time

                if duration > threshold:
                    logger.warning(
                        f"[{request_id}] {func.__name__} completed in {duration:.2f}s "
                        f"(exceeds {threshold}s threshold)"
                    )
                else:
                    logger.info(f"[{request_id}] {func.__name__} completed in {duration:.2f}s")

                return result

            except Exception as e:
                duration = time.time() - start_time
                logger.error(f"[{request_id}] {func.__name__} failed after {duration:.2f}s: {e}")
                raise

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            start_time = time.time()
            request_id = kwargs.get('request_id', 'unknown')

            try:
                result = func(*args, **kwargs)
                duration = time.time() - start_time

                if duration > threshold:
                    logger.warning(
                        f"[{request_id}] {func.__name__} completed in {duration:.2f}s "
                        f"(exceeds {threshold}s threshold)"
                    )
                else:
                    logger.info(f"[{request_id}] {func.__name__} completed in {duration:.2f}s")

                return result

            except Exception as e:
                duration = time.time() - start_time
                logger.error(f"[{request_id}] {func.__name__} failed after {duration:.2f}s: {e}")
                raise

        # 使用 asyncio.iscoroutinefunction 判断是否为异步函数
        import asyncio
        return async_wrapper if asyncio.iscoroutinefunction(func) else sync_wrapper

    return decorator


# ============ 日期验证 ============

def validate_date_format(date_str: str, format: str = "%Y-%m-%d") -> dt.date:
    """
    验证日期格式

    Args:
        date_str: 日期字符串
        format: 日期格式

    Returns:
        日期对象

    Raises:
        ValidationError: 如果格式不正确
    """
    try:
        return dt.datetime.strptime(date_str, format).date()
    except ValueError:
        raise ValidationError(f"日期格式错误，期望格式: {format}")


# ============ SQL 安全函数 ============

def sanitize_sql_identifier(identifier: str, allow_schema: bool = False) -> str:
    """
    净化SQL标识符 - 增强版

    Args:
        identifier: 要净化的标识符（表名、列名等）
        allow_schema: 是否允许 schema.table 格式

    Returns:
        净化后的安全标识符

    Raises:
        ValidationError: 如果标识符不安全
    """
    if not identifier or not isinstance(identifier, str):
        raise ValidationError("标识符不能为空")

    identifier = identifier.strip()

    # ✅ 严格的白名单验证
    if allow_schema:
        # 允许 schema.table 格式
        pattern = r'^[a-zA-Z_][a-zA-Z0-9_]*(\.[a-zA-Z_][a-zA-Z0-9_]*)?$'
    else:
        # 只允许字母、数字、下划线，且以字母或下划线开头
        pattern = r'^[a-zA-Z_][a-zA-Z0-9_]*$'

    if not re.match(pattern, identifier):
        raise ValidationError(
            f"无效的标识符格式: {identifier}。"
            "只允许字母、数字和下划线，且不能以数字开头"
        )

    # 检查长度
    if len(identifier) > 64:
        raise ValidationError(f"标识符过长: {len(identifier)} > 64")

    # 检查SQL关键字
    sql_keywords = {
        'SELECT', 'INSERT', 'UPDATE', 'DELETE', 'DROP', 'CREATE',
        'ALTER', 'TRUNCATE', 'GRANT', 'REVOKE', 'EXEC', 'EXECUTE',
        'UNION', 'WHERE', 'FROM', 'JOIN', 'AND', 'OR', 'NOT',
        'TABLE', 'DATABASE', 'INDEX', 'VIEW', 'PROCEDURE', 'FUNCTION'
    }

    if identifier.upper() in sql_keywords:
        raise ValidationError(f"不能使用SQL关键字作为标识符: {identifier}")

    # 检查系统保留字
    reserved_names = {
        'information_schema', 'mysql', 'performance_schema', 'sys',
        'pg_catalog', 'pg_toast', 'sqlite_master'
    }

    if identifier.lower() in reserved_names:
        raise ValidationError(f"不能使用系统保留名: {identifier}")

    return identifier


def safe_table_name(table_name: str) -> quoted_name:
    """
    使用 SQLAlchemy 的 quoted_name 创建安全的表名

    Args:
        table_name: 表名

    Returns:
        安全的 quoted_name 对象
    """
    # 先验证
    sanitized = sanitize_sql_identifier(table_name, allow_schema=True)

    # 使用 SQLAlchemy 的 quoted_name
    return quoted_name(sanitized, quote=True)


def safe_execute_query(
        db: Session,
        sql: Union[str, TextClause],
        params: Dict = None,
        timeout: int = None
) -> Any:
    """
    安全执行数据库查询 - 改进版

    Args:
        db: 数据库会话
        sql: SQL 查询（字符串或 TextClause）
        params: 查询参数
        timeout: 查询超时时间（秒）

    Returns:
        查询结果
    """
    if timeout is None:
        timeout = settings.query_timeout

    try:
        # ✅ 修复：根据输入类型决定是否需要 text() 包装
        if isinstance(sql, TextClause):
            stmt = sql
            # 对于 TextClause，参数绑定已经在外部完成或稍后通过 execute 传入
            # 这里主要是为了检查 SQL 注入风险，稍微转回 string 检查一下（仅用于日志警告）
            sql_str = str(stmt)
        else:
            stmt = text(sql)
            sql_str = sql

        # ⚠️ 检查是否使用了参数化查询 (仅针对字符串 SQL)
        if params is None and isinstance(sql, str) and (':' in sql or '%(' in sql):
            logger.warning(
                "SQL query appears to use parameters but none provided. "
                "This might indicate an SQL injection risk."
            )

        # 设置查询超时 (MySQL 8.0+)
        # 注意：不同的 SQLAlchemy 版本/驱动对 session 级超时的设置方式不同
        # 这里保留原有逻辑，但建议确认你的 MySQL 版本支持该语法
        if 'mysql' in str(db.bind.url):
            try:
                db.execute(text(f"SET SESSION MAX_EXECUTION_TIME={timeout * 1000}"))
            except Exception as e:
                logger.debug(f"Failed to set MAX_EXECUTION_TIME: {e}")

        # 执行查询
        # 如果是 TextClause，params 会被自动处理（如果在 text() 构建时绑定了）
        # 或者是通过 execute 的第二个参数传入
        result = db.execute(stmt, params or {})
        return result

    except Exception as e:
        error_msg = str(e).lower()

        if "maximum execution time" in error_msg or "timeout" in error_msg:
            raise CustomHTTPException(
                status_code=408,
                detail="查询执行超时"
            )

        # 记录错误但不暴露敏感信息
        logger.error(f"Query execution failed: {e}", exc_info=True)
        raise


def build_safe_query(
        table_name: str,
        columns: List[str] = None,
        where_conditions: Dict[str, Any] = None,
        limit: int = None
) -> tuple:
    """
    构建安全的参数化查询

    Args:
        table_name: 表名
        columns: 列名列表（None 表示 SELECT *）
        where_conditions: WHERE 条件字典
        limit: LIMIT 数量

    Returns:
        (sql_string, params_dict) 元组
    """
    # 验证表名
    safe_table = sanitize_sql_identifier(table_name)

    # 验证列名
    if columns:
        safe_columns = [sanitize_sql_identifier(col) for col in columns]
        columns_str = ", ".join(f"`{col}`" for col in safe_columns)
    else:
        columns_str = "*"

    # 构建 SQL
    sql_parts = [f"SELECT {columns_str} FROM `{safe_table}`"]
    params = {}

    # 添加 WHERE 条件
    if where_conditions:
        where_clauses = []
        for i, (key, value) in enumerate(where_conditions.items()):
            safe_key = sanitize_sql_identifier(key)
            param_name = f"param_{i}"
            where_clauses.append(f"`{safe_key}` = :{param_name}")
            params[param_name] = value

        sql_parts.append("WHERE " + " AND ".join(where_clauses))

    # 添加 LIMIT
    if limit is not None:
        if not isinstance(limit, int) or limit < 0:
            raise ValidationError("LIMIT must be a positive integer")
        sql_parts.append(f"LIMIT {limit}")

    sql = " ".join(sql_parts)
    return sql, params


# ============ 分页函数 ============

def paginate_results(
        query,
        page: int,
        page_size: int
) -> Dict[str, Any]:
    """
    分页查询结果

    Args:
        query: SQLAlchemy 查询对象
        page: 页码（从1开始）
        page_size: 每页数量

    Returns:
        包含分页信息的字典
    """
    total = query.count()
    items = query.offset((page - 1) * page_size).limit(page_size).all()

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": items,
        "total_pages": (total + page_size - 1) // page_size
    }


# ============ 文件和字符串工具 ============

def format_file_size(size_bytes: int) -> str:
    """
    格式化文件大小

    Args:
        size_bytes: 字节数

    Returns:
        格式化后的文件大小字符串
    """
    if size_bytes == 0:
        return "0 B"

    size_names = ["B", "KB", "MB", "GB", "TB"]
    i = 0
    size = float(size_bytes)

    while size >= 1024 and i < len(size_names) - 1:
        size /= 1024.0
        i += 1

    return f"{size:.2f} {size_names[i]}"


def sanitize_input(text: str, max_length: Optional[int] = None) -> str:
    """
    净化用户输入

    Args:
        text: 输入文本
        max_length: 最大长度

    Returns:
        净化后的文本
    """
    if not text:
        return ""

    # 移除前后空格
    sanitized = text.strip()

    # 限制长度
    if max_length and len(sanitized) > max_length:
        sanitized = sanitized[:max_length]

    # 移除潜在的XSS危险字符
    sanitized = re.sub(r'<script.*?</script>', '', sanitized, flags=re.IGNORECASE)
    sanitized = sanitized.replace('<', '&lt;').replace('>', '&gt;')

    return sanitized


# ============ 数值验证 ============

def validate_numeric_range(value: float, min_val: float, max_val: float) -> bool:
    """
    验证数值范围

    Args:
        value: 要验证的值
        min_val: 最小值
        max_val: 最大值

    Returns:
        是否在范围内
    """
    return min_val <= value <= max_val


def validate_list_length(items: List, min_length: int = 0, max_length: int = None) -> bool:
    """
    验证列表长度

    Args:
        items: 列表
        min_length: 最小长度
        max_length: 最大长度

    Returns:
        是否符合长度要求
    """
    if len(items) < min_length:
        return False

    if max_length and len(items) > max_length:
        return False

    return True


# ============ 列表工具 ============

def chunk_list(lst: List, chunk_size: int) -> List[List]:
    """
    将列表分块

    Args:
        lst: 要分块的列表
        chunk_size: 每块的大小

    Returns:
        分块后的列表
    """
    return [lst[i:i + chunk_size] for i in range(0, len(lst), chunk_size)]


# ============ 重试装饰器 ============

def retry_on_failure(
        max_retries: int = 3,
        delay: float = 1.0,
        exceptions: tuple = (Exception,)
):
    """
    重试装饰器

    Args:
        max_retries: 最大重试次数
        delay: 重试延迟（秒）
        exceptions: 要捕获的异常类型
    """
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            for attempt in range(max_retries):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    if attempt < max_retries - 1:
                        time.sleep(delay * (2 ** attempt))  # 指数退避
                        logger.warning(f"Retry {attempt + 1}/{max_retries} for {func.__name__}: {e}")
                    else:
                        logger.error(f"All retries failed for {func.__name__}: {e}")
                        raise last_exception
            raise last_exception

        return wrapper

    return decorator


# ============ 计时器上下文管理器 ============

class Timer:
    """
    计时器上下文管理器

    Example:
        with Timer("Database query"):
            result = db.execute(query)
        # 输出: Database query completed in 0.1234s
    """

    def __init__(self, name: str = "Operation"):
        self.name = name
        self.start_time = None

    def __enter__(self):
        self.start_time = time.time()
        return self

    def __exit__(self, *args):
        elapsed = time.time() - self.start_time
        logger.info(f"{self.name} completed in {elapsed:.4f}s")

# ============ 密码验证函数 ============

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """验证密码"""
    import bcrypt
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
        logging.error(f"Password verification failed: {e}", exc_info=True)
        return False

# ============ 密码哈希函数 ============

def get_password_hash(password: str) -> str:
    """获取密码哈希"""
    import bcrypt
    try:
        if isinstance(password, bytes):
            password = password.decode('utf-8')

        if len(password) > 60:
            logging.warning(f"Password too long ({len(password)} chars), truncating to 60 chars")
            password = password[:60]

        if not password:
            raise ValueError("Password cannot be empty")

        password_bytes = password.encode('utf-8')

        if len(password_bytes) > 72:
            logging.warning(f"Password bytes too long ({len(password_bytes)} bytes), truncating to 72 bytes")
            password_bytes = password_bytes[:72]

        salt = bcrypt.gensalt(rounds=12)
        hashed = bcrypt.hashpw(password_bytes, salt)
        return hashed.decode('utf-8')

    except Exception as e:
        logging.error(f"Password hashing failed: {e}", exc_info=True)
        raise ValueError(f"Failed to hash password: {str(e)}")


# ============ 随机字符串生成 ============

def generate_random_string(length: int = 32) -> str:
    """
    生成随机字符串

    Args:
        length: 字符串长度

    Returns:
        随机字符串
    """
    import hashlib
    import os
    return hashlib.sha256(os.urandom(128)).hexdigest()[:length]


# ============ 导出 ============

__all__ = [
    # 请求工具
    'get_request_id',

    # 性能监控
    'monitor_performance',
    'Timer',

    # 日期验证
    'validate_date_format',

    # SQL 安全
    'sanitize_sql_identifier',
    'safe_table_name',
    'safe_execute_query',
    'build_safe_query',

    # 分页
    'paginate_results',

    # 字符串和文件
    'format_file_size',
    'sanitize_input',

    # 验证
    'validate_numeric_range',
    'validate_list_length',

    # 列表工具
    'chunk_list',

    # 重试
    'retry_on_failure',

    # 错误处理
    'handle_api_error',

    # ✅ 添加缺失的函数
    'get_password_hash',
    'verify_password',
    'generate_random_string'
]