# backend/common/redis_client.py
import redis
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# Redis 配置常量
DEFAULT_REDIS_CONFIG = {
    'host': 'localhost',
    'port': 6379,
    'db': 0,
    'password': None,
    'decode_responses': True,
    'socket_connect_timeout': 5,
    'socket_timeout': 5,
    'retry_on_timeout': True,
    'health_check_interval': 30,
    'max_connections': 20,  # 连接池最大连接数
}


def get_redis_config() -> dict:
    """获取 Redis 配置，提供默认值"""
    config = DEFAULT_REDIS_CONFIG.copy()

    # 延迟导入 settings 避免循环依赖
    try:
        from . import settings
        if hasattr(settings, 'redis_host'):
            config['host'] = settings.redis_host
        if hasattr(settings, 'redis_port'):
            config['port'] = settings.redis_port
        if hasattr(settings, 'redis_db'):
            config['db'] = settings.redis_db
        if hasattr(settings, 'redis_password'):
            config['password'] = settings.redis_password
        if hasattr(settings, 'redis_max_connections'):
            config['max_connections'] = settings.redis_max_connections
    except ImportError:
        pass

    return config


def create_redis_client() -> Optional[redis.Redis]:
    """创建 Redis 客户端实例"""
    try:
        config = get_redis_config()

        # 创建连接池
        pool = redis.ConnectionPool(
            host=config['host'],
            port=config['port'],
            db=config['db'],
            password=config['password'],
            decode_responses=config['decode_responses'],
            socket_connect_timeout=config['socket_connect_timeout'],
            socket_timeout=config['socket_timeout'],
            max_connections=config['max_connections'],
            retry_on_timeout=config['retry_on_timeout']
        )

        # 创建 Redis 客户端
        redis_client = redis.Redis(
            connection_pool=pool,
            health_check_interval=config['health_check_interval']
        )

        # 测试连接
        redis_client.ping()
        logger.info(f"Redis connected successfully: {config['host']}:{config['port']}/{config['db']}")
        return redis_client

    except redis.ConnectionError as e:
        logger.error(f"Redis connection failed: {e}")
        logger.warning("Redis is not available, some features may be limited")
        return None
    except Exception as e:
        logger.error(f"Unexpected error creating Redis client: {e}")
        return None


# 全局 Redis 客户端实例
_redis_client: Optional[redis.Redis] = None


def get_redis() -> Optional[redis.Redis]:
    """
    获取 Redis 客户端实例（单例模式）

    Returns:
        Redis 客户端实例，如果连接失败则返回 None
    """
    global _redis_client

    # 如果已经有实例且连接正常，直接返回
    if _redis_client is not None:
        try:
            # 测试连接是否仍然有效
            _redis_client.ping()
            return _redis_client
        except (redis.ConnectionError, redis.TimeoutError) as e:
            logger.warning(f"Redis connection lost: {e}, attempting to reconnect...")
            _redis_client = None

    # 创建新连接
    _redis_client = create_redis_client()
    return _redis_client


def is_redis_available() -> bool:
    """检查 Redis 是否可用"""
    client = get_redis()
    if client is None:
        return False

    try:
        client.ping()
        return True
    except:
        return False


def get_cache_stats() -> dict:
    """获取缓存统计信息"""
    client = get_redis()
    if client is None:
        return {"status": "unavailable", "error": "Redis not connected"}

    try:
        info = client.info()
        return {
            "status": "available",
            "used_memory": info.get("used_memory_human", "N/A"),
            "connected_clients": info.get("connected_clients", 0),
            "total_commands_processed": info.get("total_commands_processed", 0),
            "keyspace_hits": info.get("keyspace_hits", 0),
            "keyspace_misses": info.get("keyspace_misses", 0),
            "uptime_in_seconds": info.get("uptime_in_seconds", 0)
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def close_redis():
    """关闭 Redis 连接"""
    global _redis_client
    if _redis_client is not None:
        try:
            _redis_client.close()
            logger.info("Redis connection closed")
        except Exception as e:
            logger.error(f"Error closing Redis connection: {e}")
        finally:
            _redis_client = None


# 为了兼容性，添加别名
redis_health_check = is_redis_available


# 创建初始连接
redis_client = get_redis()

# 导出
__all__ = [
    'redis_client',
    'get_redis',
    'is_redis_available',
    'redis_health_check',  # 添加别名以保持兼容性
    'get_cache_stats',
    'close_redis',
    'get_redis_config'
]
