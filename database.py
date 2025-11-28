"""
数据库连接管理模块
提供数据库引擎、会话管理和健康检查
适配 eb 数据库配置
"""

import logging
from contextlib import contextmanager
from typing import Generator, Optional
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError, OperationalError, DisconnectionError
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import NullPool

# ✅ 添加 Base 导入
from sqlalchemy.ext.declarative import declarative_base
Base = declarative_base()

logger = logging.getLogger(__name__)

# 数据库引擎池
_engines = {}
_session_locals = {}


def get_settings():
    """获取配置，避免循环导入"""
    try:
        from .config import settings
        return settings
    except ImportError:
        # 备用配置 - 使用 eb 数据库
        class FallbackSettings:
            # 使用您的 MySQL 配置
            mysql_host = "localhost"
            mysql_port = 3306
            mysql_db = "eb"
            mysql_user = "root"
            mysql_password = "123456"

            # 构建数据库 URL
            database_url = f"mysql+pymysql://{mysql_user}:{mysql_password}@{mysql_host}:{mysql_port}/{mysql_db}?charset=utf8mb4"

            # 连接池配置
            database_pool_size = 10
            database_max_overflow = 20
            database_pool_recycle = 3600
            debug = False

        return FallbackSettings()


def build_database_url(settings, db_name: Optional[str] = None) -> str:
    """构建数据库 URL"""
    # 优先使用 database_url（如果存在）
    if hasattr(settings, 'database_url') and settings.database_url:
        if db_name:
            # 替换数据库名
            parts = settings.database_url.rsplit('/', 1)
            base_url = parts[0]
            # 移除查询参数
            if '?' in parts[1]:
                query_params = '?' + parts[1].split('?')[1]
            else:
                query_params = '?charset=utf8mb4'
            return f"{base_url}/{db_name}{query_params}"
        return settings.database_url

    # 使用分离的配置项构建
    host = getattr(settings, 'mysql_host', 'localhost')
    port = getattr(settings, 'mysql_port', 3306)
    user = getattr(settings, 'mysql_user', 'root')
    password = getattr(settings, 'mysql_password', '123456')
    database = db_name or getattr(settings, 'mysql_db', 'eb')

    return f"mysql+pymysql://{user}:{password}@{host}:{port}/{database}?charset=utf8mb4"


def get_engine(db_name: Optional[str] = None):
    """获取数据库引擎，支持连接池和动态数据库"""
    settings = get_settings()
    engine_key = db_name or "default"

    if engine_key not in _engines:
        try:
            # 构建数据库 URL
            database_url = build_database_url(settings, db_name)

            logger.info(f"🔗 Creating database engine for: {engine_key}")
            logger.debug(f"   Database URL: {database_url.split('@')[1] if '@' in database_url else database_url}")

            # 增强的连接池配置
            engine = create_engine(
                database_url,
                pool_size=getattr(settings, 'database_pool_size', 5),  # 减少默认连接数
                max_overflow=getattr(settings, 'database_max_overflow', 10),
                pool_recycle=getattr(settings, 'database_pool_recycle', 1800),  # 30分钟回收
                pool_pre_ping=True,  # 连接前ping检测，自动处理断开的连接
                pool_timeout=30,  # 连接池超时
                pool_reset_on_return='rollback',  # 返回连接时重置
                echo=getattr(settings, 'debug', False),
                connect_args={
                    'charset': 'utf8mb4',
                    'connect_timeout': 10,
                    'read_timeout': 30,
                    'write_timeout': 30,
                    'autocommit': False,
                }
            )

            # 测试连接
            with engine.connect() as conn:
                result = conn.execute(text("SELECT 1"))
                result.fetchone()

            _engines[engine_key] = engine
            logger.info(f"✅ Database engine created successfully for: {engine_key}")

        except OperationalError as e:
            error_msg = str(e)
            logger.error(f"❌ Database connection failed for {engine_key}: {error_msg}")

            # 提供更友好的错误信息
            if "Access denied" in error_msg:
                logger.error("   💡 请检查数据库用户名和密码是否正确")
            elif "Unknown database" in error_msg:
                logger.error("   💡 数据库不存在，请先创建数据库")
                logger.error(
                    f"   💡 MySQL 命令: CREATE DATABASE {getattr(settings, 'mysql_db', 'eb')} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;")
            elif "Can't connect" in error_msg or "Connection refused" in error_msg:
                logger.error("   💡 无法连接到 MySQL 服务器，请检查:")
                logger.error("      1. MySQL 服务是否运行")
                logger.error("      2. 主机地址和端口是否正确")
                logger.error("      3. 防火墙设置")

            # 创建降级引擎（无连接池）
            try:
                logger.info("🔄 Creating fallback engine without connection pool...")
                fallback_engine = create_engine(
                    database_url,
                    poolclass=NullPool,  # 不使用连接池
                    echo=getattr(settings, 'debug', False),
                    connect_args={
                        'charset': 'utf8mb4',
                        'connect_timeout': 10,
                    }
                )
                _engines[engine_key] = fallback_engine
                logger.info("✅ Fallback engine created successfully")
            except Exception as fallback_error:
                logger.error(f"❌ Fallback engine creation also failed: {fallback_error}")
                return None

        except Exception as e:
            logger.error(f"❌ Unexpected error creating engine for {engine_key}: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return None

    return _engines.get(engine_key)


def get_session_local(db_name: Optional[str] = None):
    """获取会话工厂"""
    engine_key = db_name or "default"

    if engine_key not in _session_locals:
        engine = get_engine(db_name)
        if engine:
            _session_locals[engine_key] = sessionmaker(
                autocommit=False,
                autoflush=False,
                bind=engine,
                expire_on_commit=False,
                class_=Session
            )
            logger.debug(f"✅ Session factory created for: {engine_key}")

    return _session_locals.get(engine_key)


# 默认数据库引擎和会话工厂
default_engine = get_engine("eb")  # ✅ 明确指定default
SessionLocal = get_session_local() if default_engine else None

# ✅ 创建一个可导出的engine变量
engine = default_engine  # ✅ 添加这行


def get_db() -> Generator[Session, None, None]:
    """FastAPI依赖注入：获取数据库会话"""
    if not SessionLocal:
        logger.error("❌ Database session not available - database not configured")
        # 直接抛出 SQLAlchemyError，让上层处理
        raise SQLAlchemyError("Database not configured. Please check your database settings.")

    db = SessionLocal()
    try:
        # 测试连接是否有效
        try:
            db.execute(text("SELECT 1"))
        except Exception as test_error:
            logger.error(f"❌ Database connection test failed: {test_error}")
            db.close()
            raise SQLAlchemyError("Database connection test failed")

        yield db
        db.commit()
    except SQLAlchemyError as e:
        db.rollback()
        logger.error(f"❌ Database session error: {e}")
        # 重新抛出原始异常
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"❌ Unexpected session error: {e}")
        # 重新抛出原始异常
        raise
    finally:
        try:
            db.close()
        except Exception as close_error:
            logger.warning(f"⚠️  Error closing database session: {close_error}")


@contextmanager
def database_session(db_name: Optional[str] = None):
    """上下文管理器：数据库会话"""
    session_local = get_session_local(db_name)

    if not session_local:
        raise SQLAlchemyError(f"Database not configured for: {db_name or 'default'}")

    db = session_local()
    try:
        yield db
        db.commit()
    except Exception as e:
        db.rollback()
        logger.error(f"❌ Database session error: {e}")
        raise
    finally:
        try:
            db.close()
        except Exception as close_error:
            logger.warning(f"⚠️  Error closing database session: {close_error}")


def health_check(db_name: Optional[str] = None) -> bool:
    """数据库健康检查"""
    try:
        engine = get_engine(db_name)
        if not engine:
            logger.warning(f"⚠️  Database engine not available for: {db_name or 'default'}")
            return False

        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1 as health_check"))
            row = result.fetchone()
            if row and row[0] == 1:
                logger.debug(f"✅ Database health check passed for: {db_name or 'default'}")
                return True
            return False

    except Exception as e:
        logger.error(f"❌ Database health check failed for {db_name or 'default'}: {e}")
        return False


def get_database_info(db_name: Optional[str] = None) -> dict:
    """获取数据库信息"""
    try:
        engine = get_engine(db_name)
        if not engine:
            return {"status": "unavailable", "error": "Engine not created"}

        with engine.connect() as conn:
            # 获取数据库版本
            version_result = conn.execute(text("SELECT VERSION() as version"))
            version = version_result.fetchone()[0]

            # 获取当前数据库
            db_result = conn.execute(text("SELECT DATABASE() as current_db"))
            current_db = db_result.fetchone()[0]

            # 获取连接数
            conn_result = conn.execute(text("SHOW STATUS LIKE 'Threads_connected'"))
            connections = conn_result.fetchone()[1]

            return {
                "status": "connected",
                "version": version,
                "current_database": current_db,
                "connections": connections,
                "engine_key": db_name or "default"
            }

    except Exception as e:
        logger.error(f"❌ Failed to get database info: {e}")
        return {
            "status": "error",
            "error": str(e)
        }


def close_connections():
    """关闭所有数据库连接"""
    closed_count = 0
    for engine_key, engine in list(_engines.items()):
        try:
            engine.dispose()
            logger.info(f"✅ Closed database connection: {engine_key}")
            closed_count += 1
        except Exception as e:
            logger.error(f"❌ Error closing connection {engine_key}: {e}")

    _engines.clear()
    _session_locals.clear()

    if closed_count > 0:
        logger.info(f"✅ Total {closed_count} database connection(s) closed")


def test_connection():
    """测试数据库连接（用于调试）"""
    settings = get_settings()

    print("\n" + "=" * 80)
    print("🔍 测试数据库连接")
    print("=" * 80)

    print(f"\n📋 配置信息:")
    print(f"   主机: {getattr(settings, 'mysql_host', 'N/A')}")
    print(f"   端口: {getattr(settings, 'mysql_port', 'N/A')}")
    print(f"   数据库: {getattr(settings, 'mysql_db', 'N/A')}")
    print(f"   用户: {getattr(settings, 'mysql_user', 'N/A')}")
    print(f"   密码: {'*' * len(getattr(settings, 'mysql_password', ''))}")

    print(f"\n🔗 连接中...")
    engine = get_engine()

    if engine:
        print("✅ 连接成功！")

        info = get_database_info()
        print(f"\n📊 数据库信息:")
        for key, value in info.items():
            print(f"   {key}: {value}")

        print(f"\n🏥 健康检查: {'✅ 通过' if health_check() else '❌ 失败'}")
    else:
        print("❌ 连接失败！")

    print("=" * 80 + "\n")


# 导出
__all__ = [
    'get_engine',
    'get_db',
    'SessionLocal',
    'default_engine',
    'engine',  # ✅ 添加这行
    'database_session',
    'health_check',
    'get_database_info',
    'close_connections',
    'test_connection',
    'Base'  # ✅ 添加这行
]

# 如果直接运行此文件，执行连接测试
if __name__ == "__main__":
    test_connection()
