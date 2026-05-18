"""
工作流 API 路由 —— v1 版本。

提供 AI 内容运营助手工作流的 RESTful API 接口：

    POST   /api/v1/workflow/start          - 启动新的内容生产工作流
    GET    /api/v1/workflow/state/{id}     - 查询指定工作流的当前状态
    POST   /api/v1/workflow/resume/{id}    - 恢复被中断的工作流（选题/审稿）

工作流交互模式：
    1. 客户端 POST /start 提交 topic_direction，工作流执行到第一个中断点
       （选题选择）后挂起，返回 generated_topics 供用户选择
    2. 客户端 POST /resume/{id} action=select_topic 提交选题
    3. 工作流继续执行到第二个中断点（审稿）后挂起
    4. 客户端 POST /resume/{id} action=approve/reject 提交审核决定
    5. 如果 reject，工作流回到写稿阶段；如果 approve，继续到出图阶段直至完成

核心概念：
    - thread_id: 每个工作流实例的唯一标识（UUID），用于状态查询和恢复
    - interrupt: LangGraph 在执行 interrupt_before 指定的节点前自动挂起
    - snapshot: 工作流在某个时刻的完整状态快照，通过 aget_state() 获取
"""

from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.auth import get_current_user
from app.core.config import get_settings
from app.core.db import get_db
from app.core.models import User
from app.core.ownership import create_workflow_thread, ensure_workflow_owner, touch_workflow_thread
from app.services.local_storage import persist_generated_assets, save_article_markdown

# ---- Router 定义 ----
# APIRouter 可将路由逻辑模块化，便于版本管理和测试
router = APIRouter(prefix="/workflow", tags=["workflow"])


# ---- 请求模型 ----
# 使用 Pydantic 模型进行请求体验证，Field 定义约束和文档示例


class StartWorkflowRequest(BaseModel):
    """
    启动工作流的请求体。

    topic_direction 是唯一的必填字段，代表用户想要创作的内容方向。
    min_length=1 确保字段不为空。
    """

    topic_direction: str = Field(
        min_length=1,
        examples=["面向 Python 工程师的 AI Agent 实战"],
        description="内容创作的主题方向",
    )


class ResumeWorkflowRequest(BaseModel):
    """
    恢复被中断工作流的请求体。

    action 决定本次恢复的操作类型：
        select_topic - 从候选列表中选定一个选题
        save_article - 保存人工编辑后的文章草稿，不推进工作流
        approve      - 审稿通过，工作流进入出图阶段
        reject       - 审稿驳回，工作流回到写稿阶段
        continue     - 从非人工中断的内部节点继续执行，用于请求中断后的恢复

    data 的内容取决于 action 类型：
        select_topic → {"selected_topic": "LangGraph入门"}
        save_article → {"article_content": "人工编辑后的 Markdown 正文"}
        approve      → {"review_feedback": "整体不错"}（可选）
        reject       → {"review_feedback": "需要补充代码示例"}
    """

    action: Literal["select_topic", "save_article", "approve", "reject", "continue"] = Field(
        description="操作类型",
    )
    data: dict[str, Any] = Field(
        default_factory=dict,
        description="操作附带的键值对数据",
    )


# ---- 内部辅助函数 ----
# 这些函数封装了重复使用的图操作逻辑，路由函数通过它们与 LangGraph 交互


def _get_graph(request: Request) -> CompiledStateGraph:
    """
    从 FastAPI app.state 中获取已编译的工作流图。

    工作流图在 lifespan 中初始化并挂载到 app.state.workflow_graph 上，
    如果图尚未初始化（如应用刚启动），返回 503。

    Args:
        request: FastAPI Request 对象，通过 request.app.state 访问全局状态

    Returns:
        编译后的工作流图实例

    Raises:
        HTTPException 503: 图尚未初始化
    """
    graph = getattr(request.app.state, "workflow_graph", None)
    if graph is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="workflow graph 尚未初始化",
        )
    return graph


def _config(thread_id: str) -> RunnableConfig:
    """
    构建 LangGraph 运行配置。

    每个工作流实例由 thread_id 唯一标识，LangGraph 以此 key 区分
    不同的对话线程，实现多用户并发互不干扰。

    Args:
        thread_id: 工作流线程的唯一标识（UUID 字符串）

    Returns:
        包含 thread_id 的 RunnableConfig 字典
    """
    return {"configurable": {"thread_id": thread_id}}


def _snapshot_payload(thread_id: str, snapshot: Any) -> dict[str, Any]:
    """
    将 LangGraph 的状态快照转换为 API 响应格式。

    快照包含当前状态值（values）和待执行的下一个节点列表（next）。
    next 为空表示工作流已结束（到达 END）。

    Args:
        thread_id: 工作流线程 ID
        snapshot: LangGraph aget_state() 返回的状态快照对象

    Returns:
        面向前端的标准化响应，包含 stage / available_actions / data 等字段，
        同时保留 state 方便调试和向后兼容
    """
    # snapshot.values 是 AgentState 字典，snapshot.next 是待执行节点名列表
    values = dict(snapshot.values or {})
    next_nodes = list(snapshot.next or ())
    status_value = str(values.get("status", "unknown"))
    stage = _infer_stage(status_value, next_nodes)
    return {
        "thread_id": thread_id,
        "status": status_value,
        "stage": stage,
        "message": _stage_message(stage, status_value),
        "next": next_nodes,
        "is_completed": not next_nodes,  # 没有下一个节点 = 工作流已结束
        "available_actions": _available_actions(stage),
        "data": _workflow_data(values),
        "state": values,  # 完整状态供调试和旧客户端兼容
    }


def _snapshot_summary(
    thread_id: str,
    snapshot: Any,
    updated_at: Any,
    checkpoint_count: int,
) -> dict[str, Any]:
    """
    将完整快照压缩成历史列表可展示的摘要。

    历史列表只需要稳定的业务字段；点击某条历史记录时，前端仍通过
    /state/{thread_id} 获取完整 Graph 状态继续操作。
    """
    payload = _snapshot_payload(thread_id, snapshot)
    values = dict(snapshot.values or {})
    data = payload["data"]
    selected_topic = str(data.get("selected_topic") or "")
    topic_direction = str(data.get("topic_direction") or "")
    title = selected_topic or topic_direction or short_thread_id(thread_id)
    updated_at_value = updated_at.isoformat() if hasattr(updated_at, "isoformat") else updated_at

    return {
        "thread_id": thread_id,
        "title": title,
        "stage": payload["stage"],
        "status": payload["status"],
        "message": payload["message"],
        "next": payload["next"],
        "is_completed": payload["is_completed"],
        "available_actions": payload["available_actions"],
        "updated_at": updated_at_value,
        "checkpoint_count": checkpoint_count,
        "topic_direction": topic_direction,
        "selected_topic": selected_topic,
        "article_preview": data["article"]["preview"],
        "article_length": data["article"]["length"],
        "review_decision": data["review"]["decision"],
        "visual_count": len(values.get("visual_points") or []),
        "image_count": len(values.get("image_urls") or []),
    }


def short_thread_id(thread_id: str) -> str:
    return f"{thread_id[:8]}...{thread_id[-4:]}"


def _asset_update_node(stage: str) -> str:
    if stage == "completed":
        return "generate_images"
    if stage == "image_generation":
        return "extract_visuals"
    if stage == "draft_review":
        return "write_draft"
    if stage == "topic_selection":
        return "plan_topics"
    return "write_draft"


def _infer_stage(status_value: str, next_nodes: list[str]) -> str:
    """
    将 LangGraph 的底层节点/状态映射为前端可理解的业务阶段。

    业务阶段比节点名更稳定，适合前端做页面切换和按钮展示。
    """
    if "human_selection_node" in next_nodes:
        return "topic_selection"
    if "human_review_node" in next_nodes:
        return "draft_review"
    if status_value == "completed":
        return "completed"
    if status_value in {"visual_points_extracted"}:
        return "image_generation"
    if status_value in {"started", "unknown"}:
        return "starting"
    return "running"


def _stage_message(stage: str, status_value: str) -> str:
    messages = {
        "starting": "工作流已创建，正在生成候选选题",
        "topic_selection": "等待人工选择一个候选选题",
        "draft_review": "文章草稿已生成，等待人工审稿",
        "image_generation": "审稿已通过，正在生成配图",
        "completed": "内容和配图已生成完成",
        "running": "工作流正在执行",
    }
    return messages.get(stage, status_value)


def _available_actions(stage: str) -> list[dict[str, Any]]:
    if stage == "topic_selection":
        return [
            {
                "action": "select_topic",
                "label": "选择选题",
                "required_fields": ["selected_topic"],
            }
        ]
    if stage == "draft_review":
        return [
            {
                "action": "save_article",
                "label": "保存修改",
                "required_fields": ["article_content"],
            },
            {
                "action": "approve",
                "label": "通过审稿",
                "required_fields": [],
            },
            {
                "action": "reject",
                "label": "驳回重写",
                "required_fields": ["review_feedback"],
            },
        ]
    if stage == "image_generation":
        return [
            {
                "action": "continue",
                "label": "继续生成",
                "required_fields": [],
            }
        ]
    return []


def _workflow_data(values: dict[str, Any]) -> dict[str, Any]:
    article_content = str(values.get("article_content") or "")
    visual_points = list(values.get("visual_points") or [])
    image_urls = list(values.get("image_urls") or [])
    image_source_urls = list(values.get("image_source_urls") or [])

    return {
        "topic_direction": values.get("topic_direction", ""),
        "topics": list(values.get("generated_topics") or []),
        "selected_topic": values.get("selected_topic", ""),
        "article": {
            "content": article_content,
            "preview": _preview(article_content),
            "length": len(article_content),
        },
        "review": {
            "decision": values.get("review_decision", "pending"),
            "feedback": values.get("review_feedback", ""),
        },
        "visuals": [
            {
                "index": index,
                "prompt": point,
                "image_url": image_urls[index] if index < len(image_urls) else "",
            }
            for index, point in enumerate(visual_points)
        ],
        "image_urls": image_urls,
        "assets": {
            "article_url": values.get("article_url", ""),
            "visual_prompts_url": values.get("visual_prompts_url", ""),
            "manifest_url": values.get("asset_manifest_url", ""),
            "image_source_urls": image_source_urls,
        },
    }


def _preview(text: str, max_length: int = 160) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_length:
        return cleaned
    return f"{cleaned[:max_length]}..."


async def _run_until_interrupt_or_end(
    graph: CompiledStateGraph,
    graph_input: dict[str, Any] | None,
    config: RunnableConfig,
) -> None:
    """
    执行工作流直到遇到中断点或结束。

    graph.astream() 是异步生成器，每次 yield 代表一个节点执行完成。
    当遇到 interrupt_before 配置的节点时，LangGraph 自动挂起，
    生成器停止 yield。此函数消费所有 yield 事件但不处理它们，
    因为状态已通过 checkpointer 持久化。

    Args:
        graph: 编译后的工作流图
        graph_input: 初始状态（启动时传入）或 None（恢复时传入）
        config: 运行配置，包含 thread_id
    """
    async for _ in graph.astream(
        graph_input,
        config=config,
        stream_mode="updates",  # 每次 yield 一个节点的状态更新
    ):
        pass  # 状态已持久化，无需在此处理 yield 的事件


async def _get_snapshot(graph: CompiledStateGraph, thread_id: str) -> Any:
    """
    获取指定工作流线程的最新状态快照。

    aget_state() 从 checkpointer 中读取持久化的状态，如果 thread_id
    不存在则返回空快照（values 为 None）。

    Args:
        graph: 编译后的工作流图
        thread_id: 工作流线程 ID

    Returns:
        状态快照对象

    Raises:
        HTTPException 404: thread_id 不存在或读取失败
    """
    try:
        snapshot = await graph.aget_state(_config(thread_id))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"无法读取 thread_id={thread_id} 的状态: {exc}",
        ) from exc
    if not snapshot.values:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"thread_id={thread_id} 不存在或状态已过期",
        )
    return snapshot


# ---- 路由端点 ----
# 每个端点对应工作流生命周期的关键操作


@router.post("/start", status_code=status.HTTP_201_CREATED)
async def start_workflow(
    payload: StartWorkflowRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    启动一个新的内容生产工作流。

    执行流程：
        1. 生成唯一 thread_id
        2. 构建初始 AgentState（所有字段初始化为默认值）
        3. 执行工作流图直到遇到第一个中断点（human_selection_node）
        4. 返回当前状态快照，包含 LLM 生成的候选选题列表

    HTTP 状态码：
        201: 工作流创建成功（已执行到第一个中断点）
        500: 工作流执行过程中发生异常
        503: 工作流图尚未初始化

    Args:
        payload: 包含 topic_direction 的请求体
        request: FastAPI Request 对象

    Returns:
        包含 thread_id、状态和候选选题列表的响应
    """
    graph = _get_graph(request)

    # 为每个工作流实例生成唯一的 thread_id
    thread_id = str(uuid4())
    config = _config(thread_id)

    # 构建初始状态：所有字段初始化为默认值
    initial_state = {
        "thread_id": thread_id,
        "topic_direction": payload.topic_direction.strip(),
        "generated_topics": [],
        "selected_topic": "",
        "article_content": "",
        "review_feedback": "",
        "visual_points": [],
        "image_urls": [],
        "image_source_urls": [],
        "article_url": "",
        "visual_prompts_url": "",
        "asset_manifest_url": "",
        "review_decision": "pending",
        "status": "started",
    }

    try:
        # 执行到第一个中断点，状态自动持久化
        await _run_until_interrupt_or_end(graph, initial_state, config)
        # 获取最新的持久化状态
        snapshot = await graph.aget_state(config)
        await create_workflow_thread(db, thread_id=thread_id, user_id=current_user.id)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"启动工作流失败: {exc}",
        ) from exc

    response = _snapshot_payload(thread_id, snapshot)
    # 将 generated_topics 提升到顶层，方便前端直接读取
    response["generated_topics"] = response["state"].get("generated_topics", [])
    return response


@router.get("/threads")
async def list_workflow_threads(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200, description="最多返回的历史流程数量"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    查询已持久化的工作流历史。

    数据来源是 LangGraph Postgres checkpointer 的 checkpoints 表：
    - 先按 thread_id 聚合出最新 checkpoint 时间
    - 再通过 graph.aget_state(thread_id) 读取标准状态快照

    这样历史列表不依赖 checkpoint JSON 的内部 channel 结构，仍然复用当前
    API 对 Graph 状态的阶段推断和可操作动作计算。
    """
    graph = _get_graph(request)
    settings = get_settings()
    persistence_mode = getattr(request.app.state, "persistence_mode", "memory")

    if settings.mock_mode or persistence_mode != "postgres":
        return {
            "items": [],
            "total": 0,
            "persistence": persistence_mode,
            "message": "历史记录需要启用 PostgreSQL 持久化",
        }

    try:
        from sqlalchemy import text

        result = await db.execute(
            text(
                """
                SELECT
                    wt.thread_id,
                    MAX((c.checkpoint ->> 'ts')::timestamptz) AS updated_at,
                    COUNT(*) AS checkpoint_count
                FROM workflow_threads wt
                JOIN checkpoints c ON c.thread_id = wt.thread_id
                WHERE wt.user_id = :user_id
                  AND c.checkpoint_ns = ''
                GROUP BY wt.thread_id
                ORDER BY updated_at DESC NULLS LAST
                LIMIT :limit
                """
            ),
            {"user_id": current_user.id, "limit": limit},
        )
        rows = result.mappings().all()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"读取历史记录失败: {exc}",
        ) from exc

    items: list[dict[str, Any]] = []
    for row in rows:
        thread_id = str(row["thread_id"])
        try:
            snapshot = await graph.aget_state(_config(thread_id))
        except Exception:
            continue
        if not snapshot.values:
            continue
        items.append(
            _snapshot_summary(
                thread_id=thread_id,
                snapshot=snapshot,
                updated_at=row["updated_at"],
                checkpoint_count=int(row["checkpoint_count"] or 0),
            )
        )

    return {
        "items": items,
        "total": len(items),
        "persistence": persistence_mode,
    }


@router.get("/state/{thread_id}")
async def get_workflow_state(
    thread_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    查询指定工作流的当前状态。

    用于轮询工作流进度或刷新前端展示。返回完整的状态快照，
    包括当前阶段、候选选题、文章内容、审核决定等所有信息。

    Args:
        thread_id: 工作流线程 ID（由 /start 返回）
        request: FastAPI Request 对象

    Returns:
        标准化状态快照响应
    """
    graph = _get_graph(request)
    await ensure_workflow_owner(db, thread_id=thread_id, user=current_user)
    snapshot = await _get_snapshot(graph, thread_id)
    return _snapshot_payload(thread_id, snapshot)


@router.post("/persist/{thread_id}")
async def persist_workflow_assets(
    thread_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    将已有工作流的文章、配图文案和图片补存到本地。

    用于兼容功能上线前已经生成过的历史流程：如果远程图片 URL 尚未过期，
    此接口会下载图片并把 Graph 状态中的 image_urls 替换为本地 /storage URL。
    """
    graph = _get_graph(request)
    await ensure_workflow_owner(db, thread_id=thread_id, user=current_user)
    config = _config(thread_id)
    snapshot = await _get_snapshot(graph, thread_id)
    values = dict(snapshot.values or {})
    article_content = str(values.get("article_content") or "").strip()
    if not article_content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="当前工作流还没有文章内容，无法保存本地资产",
        )

    visual_points = list(values.get("visual_points") or [])
    image_urls = list(values.get("image_urls") or [])
    assets = await persist_generated_assets(
        thread_id=thread_id,
        article_content=article_content,
        visual_points=visual_points,
        image_urls=image_urls,
    )

    payload = _snapshot_payload(thread_id, snapshot)
    updates = {
        "thread_id": thread_id,
        "article_url": assets["article_url"],
        "visual_prompts_url": assets["visual_prompts_url"],
        "asset_manifest_url": assets["manifest_url"],
        "image_source_urls": assets["image_source_urls"],
    }
    if image_urls:
        updates["image_urls"] = assets["image_urls"]

    await graph.aupdate_state(
        config,
        updates,
        as_node=_asset_update_node(payload["stage"]),
    )
    await touch_workflow_thread(db, thread_id=thread_id, user=current_user)
    updated_snapshot = await graph.aget_state(config)
    return _snapshot_payload(thread_id, updated_snapshot)


@router.post("/resume/{thread_id}")
async def resume_workflow(
    thread_id: str,
    payload: ResumeWorkflowRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """
    恢复被中断的工作流。

    根据 action 类型执行不同操作：

    select_topic（选题）：
        - 校验当前处于 human_selection_node 中断点
        - 校验 selected_topic 非空且在 generated_topics 列表中
        - 通过 aupdate_state 将 selected_topic 注入状态
        - 从 plan_topics 节点的输出位置恢复执行

    approve/reject（审稿）：
        - 校验当前处于 human_review_node 中断点
        - approve: 直接将 review_decision 设为 approved
        - reject: 必须附带 review_feedback，将 review_decision 设为 rejected
        - 从 write_draft 节点的输出位置恢复执行

    aupdate_state 的 as_node 参数：
        指定将状态更新插入到哪个节点之后。例如 as_node="plan_topics"
        表示将 selected_topic 注入到 plan_topics 输出之后，
        然后从 plan_topics 的下一个节点（human_selection_node）继续执行。

    Args:
        thread_id: 工作流线程 ID
        payload: 恢复操作类型和附带数据
        request: FastAPI Request 对象

    Returns:
        更新后的工作流状态快照

    Raises:
        HTTPException 400: 参数校验失败或工作流不在可恢复状态
        HTTPException 404: thread_id 不存在
        HTTPException 500: 工作流执行异常
    """
    graph = _get_graph(request)
    await ensure_workflow_owner(db, thread_id=thread_id, user=current_user)
    config = _config(thread_id)

    # 获取当前快照，确认工作流在正确的断点
    snapshot = await _get_snapshot(graph, thread_id)
    next_nodes = set(snapshot.next or ())

    try:
        if payload.action == "select_topic":
            # ---- 选题操作：在 topic_selection 中断点 ----
            if "human_selection_node" not in next_nodes:
                raise ValueError("当前工作流不在选题中断点")
            selected_topic = str(payload.data.get("selected_topic", "")).strip()
            generated_topics = snapshot.values.get("generated_topics", [])

            if not selected_topic:
                raise ValueError("data.selected_topic 不能为空")
            if generated_topics and selected_topic not in generated_topics:
                raise ValueError("data.selected_topic 必须来自 generated_topics")

            # 将人工选择注入到 plan_topics 输出之后
            resume_config = await graph.aupdate_state(
                config,
                {
                    "thread_id": thread_id,
                    "selected_topic": selected_topic,
                    "status": "topic_selected_by_human",
                },
                as_node="plan_topics",
            )

        elif payload.action in {"approve", "reject"}:
            # ---- 审稿操作：在 human_review_node 中断点 ----
            if "human_review_node" not in next_nodes:
                raise ValueError("当前工作流不在审稿中断点")

            if payload.action == "approve":
                # 通过：只需设置 review_decision，反馈可选
                updates = {
                    "thread_id": thread_id,
                    "review_decision": "approved",
                    "review_feedback": str(payload.data.get("review_feedback", "")).strip(),
                    "status": "review_approved_by_human",
                }
            else:
                # 驳回：必须提供 review_feedback 说明修改原因
                feedback = str(
                    payload.data.get("review_feedback")
                    or payload.data.get("feedback")
                    or ""
                ).strip()
                if not feedback:
                    raise ValueError("驳回时 data.review_feedback 不能为空")
                updates = {
                    "thread_id": thread_id,
                    "review_decision": "rejected",
                    "review_feedback": feedback,
                    "status": "review_rejected_by_human",
                }

            # 将审稿决定注入到 write_draft 输出之后
            resume_config = await graph.aupdate_state(
                config,
                updates,
                as_node="write_draft",
            )
        elif payload.action == "save_article":
            # ---- 保存编辑稿：仅更新文章内容，不推进工作流 ----
            if "human_review_node" not in next_nodes:
                raise ValueError("当前工作流不在审稿中断点，无法保存文章")

            article_content = str(payload.data.get("article_content", "")).strip()
            if not article_content:
                raise ValueError("data.article_content 不能为空")

            article_url = save_article_markdown(thread_id, article_content)
            await graph.aupdate_state(
                config,
                {
                    "thread_id": thread_id,
                    "article_content": article_content,
                    "article_url": article_url,
                    "status": "waiting_for_review",
                },
                as_node="write_draft",
            )
            await touch_workflow_thread(db, thread_id=thread_id, user=current_user)
            updated_snapshot = await graph.aget_state(config)
            return _snapshot_payload(thread_id, updated_snapshot)
        elif payload.action == "continue":
            # ---- 继续内部节点：用于请求被中断后从非人工节点恢复 ----
            if "human_selection_node" in next_nodes or "human_review_node" in next_nodes:
                raise ValueError("当前工作流正在等待人工操作，不能自动继续")
            resume_config = config
        else:
            raise ValueError(f"不支持的 action: {payload.action}")

        # 从注入点继续执行，直到下一个中断点或结束
        await _run_until_interrupt_or_end(graph, None, resume_config)
        await touch_workflow_thread(db, thread_id=thread_id, user=current_user)
        updated_snapshot = await graph.aget_state(config)

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"恢复工作流失败: {exc}",
        ) from exc

    return _snapshot_payload(thread_id, updated_snapshot)
