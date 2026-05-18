"""
LangGraph Checkpointer 工具模块。

提供 PostgreSQL 检查点的初始化和生命周期管理。
检查点是 LangGraph 持久化工作流状态的核心机制：
- 每个节点的执行结果自动保存到检查点
- 工作流被中断后可通过 thread_id 恢复到中断前的状态
- 支持人工审核节点处的长时间暂停（数小时甚至数天）

架构说明：
    AsyncPostgresSaver 是一个异步上下文管理器，需要手动管理 __aenter__ / __aexit__。
    CheckpointerHandle 封装了这对 enter/exit 操作，对外暴露统一的 aclose() 接口，
    让调用方（main.py 的 lifespan）用一致的方式释放资源。
"""

from types import TracebackType
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver


class CheckpointerHandle:
    """
    检查点资源句柄，封装 AsyncPostgresSaver 的生命周期。

    AsyncPostgresSaver 通过 from_conn_string() 创建后需要先 __aenter__() 获取实例，
    再调用 setup() 建表，最后通过 __aexit__() 释放连接池。

    属性：
        checkpointer: AsyncPostgresSaver 实例，传给 build_workflow() 的 checkpointer 参数
        context_manager: 原始的异步上下文管理器，在 aclose() 时释放
    """

    def __init__(self, context_manager: Any, checkpointer: AsyncPostgresSaver) -> None:
        """
        Args:
            context_manager: AsyncPostgresSaver.from_conn_string() 返回的上下文管理器
            checkpointer: 通过 context_manager.__aenter__() 获取的检查点实例
        """
        self.context_manager = context_manager
        self.checkpointer = checkpointer

    async def aclose(
        self,
        exc_type: type[BaseException] | None = None,
        exc: BaseException | None = None,
        traceback: TracebackType | None = None,
    ) -> None:
        """
        释放检查点占用的 PostgreSQL 连接池资源。

        参数签名与 __aexit__ 保持一致，便于在 lifespan 的 finally 块中统一调用。

        Args:
            exc_type: 如果因异常退出，传入异常类型；正常退出为 None
            exc: 异常实例或 None
            traceback: traceback 对象或 None
        """
        await self.context_manager.__aexit__(exc_type, exc, traceback)


async def setup_checkpointer(database_url: str) -> CheckpointerHandle:
    """
    创建并初始化 PostgreSQL 检查点实例。

    执行步骤：
        1. 使用 psycopg 连接字符串创建 AsyncPostgresSaver 上下文管理器
        2. 进入上下文（__aenter__），获取检查点实例并建立连接池
        3. 调用 setup() 在数据库中创建检查点所需的表（如果不存在）
        4. 包装为 CheckpointerHandle 返回

    如果 setup() 失败，会确保 __aexit__ 被调用以释放连接，避免泄漏。

    Args:
        database_url: psycopg 兼容的 PostgreSQL 连接字符串，
                      如 "postgresql://user:pass@localhost:5432/dbname"

    Returns:
        CheckpointerHandle: 包含已就绪的 AsyncPostgresSaver 实例的句柄

    Raises:
        各类 psycopg/SQLAlchemy 异常：数据库连接失败或权限不足时抛出
    """
    # 步骤 1：创建上下文管理器（此时尚未建立连接）
    context_manager = AsyncPostgresSaver.from_conn_string(database_url)
    # 步骤 2：进入上下文，建立数据库连接
    checkpointer = await context_manager.__aenter__()
    try:
        # 步骤 3：确保检查点所需的表存在
        await checkpointer.setup()
    except Exception as exc:
        # setup 失败时释放已建立的连接，避免连接泄漏
        await context_manager.__aexit__(type(exc), exc, exc.__traceback__)
        raise
    # 步骤 4：返回包装好的句柄
    return CheckpointerHandle(context_manager, checkpointer)
