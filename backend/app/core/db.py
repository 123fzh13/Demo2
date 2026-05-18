"""
数据库引擎与会话管理。

使用 SQLAlchemy 2.0 异步引擎连接 PostgreSQL，提供：
- 全局 AsyncEngine 实例（应用级别复用）
- 异步 session 工厂（FastAPI 依赖注入使用）
- 数据库连接健康检查
- 引擎资源释放
"""

from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import get_settings
from app.core.models import Base

# 模块加载时获取配置，不通过 get_settings() 以避免测试中的缓存问题
settings = get_settings()

# ---- 数据库引擎 ----
# create_async_engine 创建异步引擎，是整个应用与数据库交互的入口。
# pool_pre_ping=True 确保每次从连接池获取连接前先 ping 一下，
# 避免使用已被数据库端关闭的无效连接（适合长空闲场景）。
engine: AsyncEngine = create_async_engine(
    settings.sqlalchemy_database_url,
    echo=settings.sql_echo,  # True 时在控制台打印所有 SQL 语句
    pool_pre_ping=True,
)

# ---- 异步 Session 工厂 ----
# async_sessionmaker 生成一个可调用的工厂，每次调用返回新的 AsyncSession。
# expire_on_commit=False 避免 session.commit() 后将实例标记为 expired，
# 这样在 commit 之后仍然可以访问已加载的对象属性而无需重新查询。
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncIterator[AsyncSession]:
    """
    获取数据库 session 的异步生成器，用于 FastAPI 依赖注入。

    使用 async with 管理 session 生命周期：
    - 进入时创建新 session
    - 发生异常时自动回滚事务
    - 退出时自动关闭 session 归还连接

    示例：
        @app.get("/items")
        async def list_items(db: AsyncSession = Depends(get_db)):
            result = await db.execute(select(Item))
            return result.scalars().all()
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            # 发生任何异常时回滚当前事务，避免脏数据或锁残留
            await session.rollback()
            raise


async def ping_database() -> None:
    """
    测试数据库连接是否正常。

    执行 SELECT 1 轻量查询，如果连接失败会抛出异常，
    应用启动时调用此函数确保数据库可达。
    """
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def init_business_tables() -> None:
    """
    创建应用业务表。

    本项目暂不引入 Alembic，启动时用 SQLAlchemy metadata 自动创建缺失表。
    LangGraph 的 checkpoint 表仍由 checkpointer 初始化流程负责。
    """
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


async def dispose_engine() -> None:
    """
    释放数据库引擎占用的所有连接资源。

    在应用关闭时调用，确保连接池中的连接被正确释放，
    避免进程退出时出现连接泄漏警告。
    """
    await engine.dispose()
