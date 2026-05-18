"""
FastAPI 应用入口。

负责 FastAPI 实例的创建、生命周期管理、路由注册和服务器启动。
是连接 HTTP 层（FastAPI）与业务逻辑层（LangGraph 工作流）的桥梁。

启动方式：
    # 方式一：uvicorn（推荐，支持热重载）
    cd backend
    uvicorn app.main:app --reload

    # 方式二：直接运行
    cd backend
    python app/main.py

架构分层：
    main.py (本文件)     ← HTTP 层，FastAPI 入口
    api/v1/workflow.py   ← 路由层，API 端点定义
    graph/workflow.py    ← 业务编排层，LangGraph 工作流图
    graph/nodes/content.py ← 节点层，各阶段的业务逻辑
    services/            ← 服务层，LLM / 图片生成（Mock 或真实 API）
    core/                ← 基础设施层，配置、数据库
"""

import sys
import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

# psycopg async connections do not support Windows' default ProactorEventLoop.
# Set the compatible selector policy before FastAPI lifespan opens Postgres.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def selector_event_loop_factory() -> asyncio.AbstractEventLoop:
    """
    Uvicorn 0.47 defaults to ProactorEventLoop on Windows when launched without
    subprocesses. psycopg async requires SelectorEventLoop, so direct local
    startup uses this loop factory.
    """
    return asyncio.SelectorEventLoop()

# 支持直接运行 `python app/main.py` 而不使用 -m 方式
# 当 __name__ == "__main__" 且 __package__ 为 None 时，
# 说明是通过 `python path/to/main.py` 运行的，此时需要手动将
# backend 目录加入 sys.path，使 `app` 可作为包被导入
if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import FileResponse
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import get_current_user
from app.api.v1.auth import router as auth_router
from app.api.v1.workflow import router as workflow_router
from app.core.config import get_settings
from app.core.db import get_db
from app.core.models import User
from app.core.ownership import claim_legacy_threads_for_first_user, ensure_workflow_owner
from app.graph.workflow import build_workflow
from app.services.image_factory import get_image_service
from app.services.llm_factory import get_llm_service


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    FastAPI 应用生命周期管理器。

    在应用启动时初始化工作流图和检查点，在应用关闭时释放资源。
    lifespan 模式是 FastAPI 推荐的生命周期管理方式，替代了旧的 on_event 装饰器。

    两种运行模式（由 MOCK_MODE 配置控制）：

    MOCK_MODE=True（默认）：
        - 使用 InMemorySaver 作为检查点（内存存储，重启即丢失）
        - 不需要数据库
        - 适合本地开发和原型验证

    MOCK_MODE=False：
        - 使用 AsyncPostgresSaver 连接 PostgreSQL
        - 检查点持久化到数据库，支持服务重启后恢复
        - 执行数据库健康检查和表初始化
        - 适合生产或类生产环境

    生命周期阶段：
        yield 之前 → 启动阶段（应用启动时执行）
        yield 之后 → 关闭阶段（应用关闭时执行，即使发生异常也会执行）
    """
    settings = get_settings()

    # ---- Mock 模式：使用内存检查点，零外部依赖 ----
    if settings.mock_mode:
        app.state.persistence_mode = "memory"
        # InMemorySaver 将所有状态保存在内存 dict 中
        # 优点：零配置启动；缺点：服务重启后所有工作流状态丢失
        app.state.workflow_graph = build_workflow(InMemorySaver())
        yield
        return  # Mock 模式无需清理资源

    # ---- 生产模式：使用 PostgreSQL 检查点 ----
    # 延迟导入：仅在非 Mock 模式下才导入数据库相关模块
    # 这样 Mock 模式下即使 psycopg 未安装也不会报错
    from app.core.db import AsyncSessionLocal, dispose_engine, init_business_tables, ping_database
    from app.graph.utils import CheckpointerHandle, setup_checkpointer

    checkpointer_handle: CheckpointerHandle | None = None
    try:
        # 启动阶段：验证数据库连通性
        await ping_database()
        # 创建 users / workflow_threads 等业务表
        await init_business_tables()
        # 初始化 PostgreSQL 检查点（创建连接池、建表）
        checkpointer_handle = await setup_checkpointer(settings.checkpoint_database_url)
        async with AsyncSessionLocal() as session:
            await claim_legacy_threads_for_first_user(session)
            await session.commit()
        # 挂载到 app.state，供路由端点访问
        app.state.checkpointer_handle = checkpointer_handle
        app.state.persistence_mode = "postgres"
        app.state.workflow_graph = build_workflow(checkpointer_handle.checkpointer)
        yield  # ← 应用正常运行期间
    finally:
        # 关闭阶段：无论启动是否成功，确保释放数据库连接
        # finally 保证即使 startup 阶段抛出异常也会执行清理
        if checkpointer_handle is not None:
            await checkpointer_handle.aclose()
        await dispose_engine()


def create_app() -> FastAPI:
    """
    创建并配置 FastAPI 应用实例。

    在 lifespan 之外完成所有不需要数据库的配置：
    - 设置应用标题（显示在 Swagger / ReDoc 文档中）
    - 注册 v1 路由（前缀 /api/v1）
    - 注册健康检查端点（前缀无版本号，用于负载均衡探测）

    Returns:
        配置完成的 FastAPI 实例，可直接被 uvicorn 加载
    """
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,  # 显示在自动生成 API 文档的标题栏
        lifespan=lifespan,  # 关联生命周期管理器
    )

    # 注册 v1 版本路由
    # prefix="/api/v1" 意味着路由的完整路径为 /api/v1/workflow/*
    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(workflow_router, prefix="/api/v1")

    storage_path = Path(settings.storage_dir).resolve()
    storage_path.mkdir(parents=True, exist_ok=True)

    @app.get(f"{settings.storage_url_prefix}/threads/{{thread_id}}/{{file_path:path}}")
    async def protected_thread_asset(
        thread_id: str,
        file_path: str,
        current_user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> FileResponse:
        """
        受登录和 thread 归属保护的本地资产访问。

        文章、配图文案、图片和 manifest 都只允许归属用户读取。
        """
        await ensure_workflow_owner(db, thread_id=thread_id, user=current_user)

        thread_root = (storage_path / "threads" / thread_id).resolve()
        target_path = (thread_root / file_path).resolve()
        try:
            target_path.relative_to(thread_root)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="非法文件路径",
            ) from exc

        if not target_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="文件不存在",
            )
        return FileResponse(target_path)

    @app.get("/health")
    async def health() -> dict[str, str]:
        """
        健康检查端点。

        供负载均衡器、Kubernetes liveness probe 或 Docker healthcheck 使用。
        返回当前运行模式，方便运维确认配置。

        Returns:
            status: 固定为 "ok"
            mode: "mock" 或 "postgres"，指示当前持久化模式
            text_llm: 当前文字 LLM 服务实现
            image_generation: 当前图片生成服务实现
        """
        text_llm_service = type(get_llm_service()).__name__
        image_service = type(get_image_service()).__name__
        return {
            "status": "ok",
            "mode": "mock" if settings.mock_mode else "postgres",
            "text_llm": text_llm_service,
            "image_generation": image_service,
        }

    return app


# ---- 模块级别实例 ----
# uvicorn 通过 `uvicorn app.main:app` 加载的正是这个变量
app = create_app()


# ---- 直接运行入口 ----
# `python app/main.py` 时触发，自动启动 uvicorn 服务器
if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        loop=selector_event_loop_factory if sys.platform == "win32" else "auto",
        reload=False,  # 直接运行时默认不启用热重载
    )
