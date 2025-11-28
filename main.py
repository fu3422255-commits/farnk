"""
DataPulse Backend Gateway - Complete Production Version
==========================================
✅ Integrated ALL modular routers (analytics, search, users, ML, monitoring, INGEST)
✅ Removed duplicate/mock routes
✅ Fixed common module imports
✅ Optimized logging output
✅ Fixed Windows console encoding issues
✅ Complete API documentation
✅ Health check endpoints
✅ Fixed DeprecationWarning by using lifespan instead of on_event
✅ Fixed import paths for common modules
✅ Fixed Python path for module imports
✅ Fixed all router import paths
✅ Fixed Redis function names

Version: 2.2.0
Last Updated: 2025-11-26
Added: Ingest module integration
"""

import logging
import sys
import io
from pathlib import Path
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

# ============ Fix Windows Console Encoding ============
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

# ============ Add Python Path ============
PROJECT_ROOT = Path(__file__).parent.parent  # .../backend
BACKEND_DIR = Path(__file__).parent  # .../backend/gateway

# 添加 backend 目录到 Python 路径
sys.path.insert(0, str(PROJECT_ROOT))

# 在导入前加载环境变量
import os
from dotenv import load_dotenv
load_dotenv(os.path.join(PROJECT_ROOT, '.env'))

# ============ Configure Basic Logging First ============
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

# ============ Import Common Modules ============
try:
    from backend.common.config import settings
    from backend.common.database import get_database_info, close_connections, health_check as db_health_check
    from backend.common.redis_client import redis_health_check, get_cache_stats
    from backend.common.middleware import setup_common_middleware
    from backend.common.exceptions import handle_api_errors
    from backend.common.models import ApiResponse
    from backend.common.utils import get_request_id

    COMMON_MODULES_AVAILABLE = True
    logger.info("✅ Common modules imported successfully!")
    logger.info(f"   Settings app_name: {settings.app_name}")

except ImportError as e:
    import warnings
    warnings.filterwarnings('ignore', category=UserWarning)
    COMMON_MODULES_AVAILABLE = False
    logger.error(f"❌ Common modules import failed: {e}")

    class Settings:
        app_name = "DataPulse"
        app_version = "2.2.0"
        environment = "development"
        host = "0.0.0.0"
        port = 8000
        log_level = "INFO"

    settings = Settings()
    ApiResponse = dict
    def get_database_info() -> dict: return {"status": "unavailable"}
    def get_cache_stats() -> dict: return {"status": "unavailable"}
    def setup_common_middleware(app): pass
    async def handle_api_errors(request: Request, exc: Exception):
        return JSONResponse(status_code=500, content={"success": False, "error": str(exc)})
    def db_health_check() -> bool: return False
    def redis_health_check() -> bool: return False

# ============ Import Routers ============

# Analytics
try:
    from backend.analytics.router import router as analytics_router, init_analytics_module
    ANALYTICS_AVAILABLE = True
    logger.info("✅ Analytics router imported successfully")
except ImportError as e:
    ANALYTICS_AVAILABLE = False
    logger.warning(f"⚠️ Analytics router not available: {e}")

# Search
try:
    from backend.search.router import router as search_router, init_search_module
    SEARCH_AVAILABLE = True
    logger.info("✅ Search router imported successfully")
except ImportError as e:
    SEARCH_AVAILABLE = False
    logger.warning(f"⚠️ Search router not available: {e}")

# Users
try:
    from backend.users.router import router as users_router, init_users_module
    USERS_AVAILABLE = True
    logger.info("✅ Users router imported successfully")
except ImportError as e:
    USERS_AVAILABLE = False
    logger.warning(f"⚠️ Users router not available: {e}")

# ML
try:
    from backend.ml_service.router import router as ml_router, init_ml_module
    ML_AVAILABLE = True
    logger.info("✅ ML router imported successfully")
except ImportError as e:
    ML_AVAILABLE = False
    logger.warning(f"⚠️ ML router not available: {e}")

# Monitoring
try:
    from backend.monitoring.router import router as monitoring_router, init_monitoring_module, performance_monitoring_middleware
    MONITORING_AVAILABLE = True
    logger.info("✅ Monitoring router imported successfully")
except ImportError as e:
    MONITORING_AVAILABLE = False
    logger.warning(f"⚠️ Monitoring router not available: {e}")

# ✅ 新增：Ingest
try:
    from backend.ingest.router import router as ingest_router, init_ingest_module
    INGEST_AVAILABLE = True
    logger.info("✅ Ingest router imported successfully")
except ImportError as e:
    INGEST_AVAILABLE = False
    logger.warning(f"⚠️ Ingest router not available: {e}")


# ============ Configure Logging ============
log_handlers = [
    logging.StreamHandler(sys.stdout),
    logging.FileHandler('datapulse_gateway.log', encoding='utf-8')
]

logging.basicConfig(
    level=getattr(logging, getattr(settings, 'log_level', 'INFO')),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=log_handlers,
    force=True
)

# ============ Application Lifecycle Management ============
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown lifecycle"""
    logger.info("=" * 80)
    logger.info("🚀 DataPulse Gateway Starting...")
    logger.info("=" * 80)
    logger.info(f"📦 Application: {settings.app_name}")
    logger.info(f"🔧 Version: {settings.app_version}")
    logger.info(f"🌍 Environment: {settings.environment}")
    logger.info(f"📌 Listening: {settings.host}:{settings.port}")
    logger.info(f"📁 Backend Dir: {BACKEND_DIR}")
    logger.info(f"📂 Common Modules: {'✅ Available' if COMMON_MODULES_AVAILABLE else '❌ Unavailable'}")

    # Check module availability
    modules_status = []
    modules_status.append("✅ Analytics" if ANALYTICS_AVAILABLE else "❌ Analytics")
    modules_status.append("✅ Search" if SEARCH_AVAILABLE else "❌ Search")
    modules_status.append("✅ Users" if USERS_AVAILABLE else "❌ Users")
    modules_status.append("✅ ML" if ML_AVAILABLE else "❌ ML")
    modules_status.append("✅ Monitoring" if MONITORING_AVAILABLE else "❌ Monitoring")
    modules_status.append("✅ Ingest" if INGEST_AVAILABLE else "❌ Ingest")  # Added Ingest

    logger.info(f"📊 Modules: {' | '.join(modules_status)}")

    # DB & Redis Checks
    if COMMON_MODULES_AVAILABLE:
        try:
            if db_health_check():
                db_info = get_database_info()
                logger.info(f"✅ Database connected: {db_info.get('current_database', 'unknown')}")
                logger.info(f"   Version: {db_info.get('version', 'unknown')}")
            else:
                logger.warning("⚠️  Database connection failed (mock mode)")
        except Exception as e:
            logger.warning(f"⚠️  Database check failed: {e}")

        try:
            if redis_health_check():
                cache_info = get_cache_stats()
                logger.info(f"✅ Redis connected")
                logger.info(f"   Memory: {cache_info.get('used_memory', 'N/A')}")
            else:
                logger.warning("⚠️  Redis connection failed (cache disabled)")
        except Exception as e:
            logger.warning(f"⚠️  Redis check failed: {e}")
    else:
        logger.info("ℹ️  Running in basic mode (Common modules unavailable)")

    # ============ Initialize Modules ============
    logger.info("🔧 Initializing modules...")

    import inspect

    if ANALYTICS_AVAILABLE:
        try:
            if inspect.iscoroutinefunction(init_analytics_module):
                await init_analytics_module(app)
            else:
                init_analytics_module(app)
            logger.info("✅ Analytics module initialized")
        except Exception as e:
            logger.error(f"❌ Analytics module initialization failed: {e}")

    if SEARCH_AVAILABLE:
        try:
            if inspect.iscoroutinefunction(init_search_module):
                await init_search_module(app)
            else:
                init_search_module(app)
            logger.info("✅ Search module initialized")
        except Exception as e:
            logger.error(f"❌ Search module initialization failed: {e}")

    if USERS_AVAILABLE:
        try:
            if inspect.iscoroutinefunction(init_users_module):
                await init_users_module(app)
            else:
                init_users_module(app)
            logger.info("✅ Users module initialized")
        except Exception as e:
            logger.error(f"❌ Users module initialization failed: {e}")

    if ML_AVAILABLE:
        try:
            if inspect.iscoroutinefunction(init_ml_module):
                await init_ml_module(app)
            else:
                init_ml_module(app)
            logger.info("✅ ML module initialized")
        except Exception as e:
            logger.error(f"❌ ML module initialization failed: {e}")

    if MONITORING_AVAILABLE:
        try:
            if inspect.iscoroutinefunction(init_monitoring_module):
                await init_monitoring_module(app)
            else:
                init_monitoring_module(app)
            logger.info("✅ Monitoring module initialized")
        except Exception as e:
            logger.error(f"❌ Monitoring module initialization failed: {e}")

    # ✅ 新增：初始化 Ingest 模块
    if INGEST_AVAILABLE:
        try:
            if inspect.iscoroutinefunction(init_ingest_module):
                await init_ingest_module(app)
            else:
                init_ingest_module(app)
            logger.info("✅ Ingest module initialized")
        except Exception as e:
            logger.error(f"❌ Ingest module initialization failed: {e}")

    logger.info("=" * 80)
    logger.info("✅ DataPulse Gateway Started!")
    logger.info(f"📖 API Docs: http://{settings.host}:{settings.port}/api/docs")
    logger.info("=" * 80)

    yield

    logger.info("🛑 DataPulse Gateway Shutting Down...")
    if COMMON_MODULES_AVAILABLE:
        try:
            close_connections()
            logger.info("✅ Database connections closed")
        except:
            pass
    logger.info("👋 Goodbye!")

# ============ Create FastAPI Application ============
app = FastAPI(
    title=f"{settings.app_name} API Gateway",
    description="""
    ## DataPulse - Enterprise Business Intelligence Platform
    
    Complete API Gateway providing:
    
    ### 🔐 Authentication & Authorization
    - User registration, login, JWT management
    - Role-based access control (RBAC)
    
    ### 📊 Analytics Services
    - KPI dashboard, Funnel analysis
    - Advanced data visualization
    
    ### 🔍 Search Services
    - Multi-table search, Full-text search
    
    ### 🤖 Machine Learning Services
    - Sales forecasting, Fraud detection
    - Churn prediction, Recommendations
    
    ### 📈 Monitoring Services
    - System metrics, Performance tracking
    
    ### 📥 Data Ingestion Services (New)
    - File validation, Bulk upload
    - Async processing, Job management
    """,
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

# ============ Setup Middleware ============
if COMMON_MODULES_AVAILABLE:
    try:
        setup_common_middleware(app)
        logger.info("✅ Common middleware configured successfully")
    except Exception as e:
        logger.warning(f"⚠️  Common middleware configuration failed: {e}")
else:
    from fastapi.middleware.cors import CORSMiddleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

if MONITORING_AVAILABLE:
    try:
        app.middleware("http")(performance_monitoring_middleware)
        logger.info("✅ Performance monitoring middleware registered")
    except Exception:
        pass

# ============ Include Routers ============
if ANALYTICS_AVAILABLE:
    app.include_router(analytics_router)
    logger.info("✅ Analytics router registered at /api/v1/analytics")

if SEARCH_AVAILABLE:
    app.include_router(search_router)
    logger.info("✅ Search router registered at /api/v1/search")

if USERS_AVAILABLE:
    app.include_router(users_router)
    logger.info("✅ Users router registered at /api/v1/users")

if ML_AVAILABLE:
    app.include_router(ml_router)
    logger.info("✅ ML router registered at /api/v1/ml")

if MONITORING_AVAILABLE:
    app.include_router(monitoring_router)
    logger.info("✅ Monitoring router registered at /api/v1/monitoring")

# ✅ 新增：挂载 Ingest 路由
if INGEST_AVAILABLE:
    # 注意：ingest/router.py 里 prefix="/ingest"，这里再加 prefix="/api/v1"
    # 最终路径：/api/v1/ingest/validate-file
    app.include_router(ingest_router, prefix="/api/v1")
    logger.info("✅ Ingest router registered at /api/v1/ingest")

# ============ Global Exception Handlers ============
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global exception handler"""
    if COMMON_MODULES_AVAILABLE:
        try:
            return await handle_api_errors(request, exc)
        except:
            pass

    logger.error(f"Unhandled exception: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "error": "Internal server error",
            "detail": str(exc) if settings.environment == "development" else "Please contact administrator"
        }
    )

# ============ Root Routes ============
@app.get("/", tags=["Status"])
async def root():
    """
    Root endpoint - API status information
    """
    return {
        "service": f"{settings.app_name} API Gateway",
        "version": settings.app_version,
        "status": "operational",
        "mode": "full" if COMMON_MODULES_AVAILABLE else "basic",
        "environment": settings.environment,
        "timestamp": datetime.utcnow().isoformat(),
        "docs": "/api/docs",
        "modules": {
            "analytics": ANALYTICS_AVAILABLE,
            "search": SEARCH_AVAILABLE,
            "users": USERS_AVAILABLE,
            "machine_learning": ML_AVAILABLE,
            "monitoring": MONITORING_AVAILABLE,
            "ingest": INGEST_AVAILABLE,  # Added
        },
        "endpoints": {
            "analytics": "/api/v1/analytics" if ANALYTICS_AVAILABLE else None,
            "search": "/api/v1/search" if SEARCH_AVAILABLE else None,
            "users": "/api/v1/users" if USERS_AVAILABLE else None,
            "ml": "/api/v1/ml" if ML_AVAILABLE else None,
            "monitoring": "/api/v1/monitoring" if MONITORING_AVAILABLE else None,
            "ingest": "/api/v1/ingest" if INGEST_AVAILABLE else None
        }
    }

@app.get("/health", tags=["Status"])
async def health_check():
    """
    Comprehensive health check
    """
    health_status = {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
        "version": settings.app_version,
        "services": {},
        "modules": {
            "analytics": "available" if ANALYTICS_AVAILABLE else "unavailable",
            "search": "available" if SEARCH_AVAILABLE else "unavailable",
            "users": "available" if USERS_AVAILABLE else "unavailable",
            "machine_learning": "available" if ML_AVAILABLE else "unavailable",
            "monitoring": "available" if MONITORING_AVAILABLE else "unavailable",
            "ingest": "available" if INGEST_AVAILABLE else "unavailable"
        }
    }

    if COMMON_MODULES_AVAILABLE:
        try:
            db_healthy = db_health_check()
            health_status["services"]["database"] = "healthy" if db_healthy else "unhealthy"
        except Exception as e:
            health_status["services"]["database"] = f"error: {str(e)}"

        try:
            redis_healthy = redis_health_check()
            health_status["services"]["redis"] = "healthy" if redis_healthy else "unhealthy"
        except Exception as e:
            health_status["services"]["redis"] = f"error: {str(e)}"

    return health_status

@app.get("/api/v1/system/info", tags=["System"])
async def get_system_info():
    """
    Get detailed system information
    """
    info = {
        "app_name": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
        "mode": "full" if COMMON_MODULES_AVAILABLE else "basic",
        "python_version": sys.version,
        "backend_path": str(BACKEND_DIR),
        "features": {
            "authentication": USERS_AVAILABLE,
            "analytics": ANALYTICS_AVAILABLE,
            "search": SEARCH_AVAILABLE,
            "machine_learning": ML_AVAILABLE,
            "monitoring": MONITORING_AVAILABLE,
            "ingest": INGEST_AVAILABLE,
            "database": COMMON_MODULES_AVAILABLE,
            "cache": COMMON_MODULES_AVAILABLE
        },
        "api_endpoints": {
            "total_routes": len([route for route in app.routes]),
            "docs": "/api/docs",
            "health": "/health",
            "openapi": "/api/openapi.json"
        }
    }
    return {"success": True, "data": info}

@app.get("/api/v1/routes", tags=["System"])
async def list_routes():
    """
    List all available API routes
    """
    routes = []
    for route in app.routes:
        if hasattr(route, "methods") and hasattr(route, "path"):
            routes.append({
                "path": route.path,
                "methods": list(route.methods),
                "name": route.name,
                "tags": getattr(route, "tags", [])
            })

    return {
        "success": True,
        "data": {
            "total_routes": len(routes),
            "routes": sorted(routes, key=lambda x: x["path"])
        }
    }

# ============ Run Server ============
if __name__ == "__main__":
    logger.info(f"🚀 Starting DataPulse Gateway...")
    logger.info(f"🌐 Listening on: {settings.host}:{settings.port}")
    logger.info(f"📖 API Docs: http://{settings.host}:{settings.port}/api/docs")

    uvicorn.run(
        "main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.environment == "development",
        log_level="info",
        access_log=True
    )