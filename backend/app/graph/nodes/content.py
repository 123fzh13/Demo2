"""
工作流节点实现 —— 内容生产相关。

定义了 AI 内容运营助手工作流中六个核心节点的处理逻辑：
    1. plan_topics           - 选题规划（LLM 生成候选选题）
    2. human_selection_node   - 人工选题（中断点，等待用户选择）
    3. write_draft            - 文章撰写（LLM 生成文章草稿）
    4. human_review_node      - 人工审稿（中断点，等待审核决定）
    5. extract_visuals        - 视觉提炼（从文章中提取配图要点）
    6. generate_images        - 图片生成（根据要点生成配图）

每个节点函数签名统一为：
    async def node_name(state: AgentState) -> dict[str, object]

接收当前状态，返回一个增量字典，LangGraph 会自动将返回的字典合并到全局状态中。
"""

from langgraph.config import get_config

from app.graph.state import AgentState
from app.services.image_factory import get_image_service
from app.services.local_storage import persist_generated_assets, save_article_markdown
from app.services.llm_factory import get_llm_service

# 模块级别的服务实例，所有节点函数共享
# TEXT_LLM_PROVIDER=auto 时，有火山 API Key 就走真实 LLM，否则回退 Mock
llm_service = get_llm_service()
# IMAGE_PROVIDER=auto 时，有火山 API Key 就走真实图片生成，否则回退 Mock
image_service = get_image_service()


def _current_thread_id(state: AgentState) -> str:
    thread_id = str(state.get("thread_id") or "").strip()
    if thread_id:
        return thread_id
    try:
        config = get_config()
    except RuntimeError:
        return "unknown-thread"
    return str(config.get("configurable", {}).get("thread_id") or "unknown-thread")


# ============================================================================
# 阶段一：选题规划
# ============================================================================


async def plan_topics(state: AgentState) -> dict[str, object]:
    """
    根据用户输入的主题方向，由 LLM 生成 3~5 个候选选题。

    这是工作流的第一个节点（紧接 START），接收用户在 API 中提交的 topic_direction，
    调用 LLM 生成候选选题列表。该节点会重置所有下游字段为空值，
    确保每次新流程启动时状态干净。

    Args:
        state: 当前工作流状态，必须包含 topic_direction

    Returns:
        包含 generated_topics 的增量字典，同时重置 downstream 字段

    Raises:
        ValueError: topic_direction 为空时抛出
    """
    topic_direction = state.get("topic_direction", "").strip()
    if not topic_direction:
        raise ValueError("topic_direction 不能为空")

    # 调用 LLM 服务生成候选选题（Mock 模式返回固定列表）
    topics = await llm_service.plan_topics(topic_direction)

    # 重置所有下游字段，确保从干净状态开始
    return {
        "thread_id": _current_thread_id(state),
        "generated_topics": topics,
        "selected_topic": "",
        "article_content": "",
        "review_feedback": "",
        "visual_points": [],
        "image_urls": [],
        "review_decision": "pending",
        "status": "waiting_for_topic_selection",
    }


# ============================================================================
# 阶段二：人工选题（中断点）
# ============================================================================


async def human_selection_node(state: AgentState) -> dict[str, object]:
    """
    人工选题中断点 —— 等待用户从候选列表中选定最终选题。

    此节点在工作流图配置中注册为 interrupt_before，意味着 LangGraph 执行到
    此节点前会自动挂起，等待外部通过 API 调用 aupdate_state() 填入 selected_topic。

    节点逻辑为校验：确保 selected_topic 已被填入且来自 generated_topics 列表。

    Args:
        state: 当前状态，必须已包含 selected_topic

    Returns:
        仅更新 status 为 "topic_selected"

    Raises:
        ValueError: selected_topic 为空或不在 generated_topics 中
    """
    selected_topic = state.get("selected_topic", "").strip()
    generated_topics = state.get("generated_topics", [])

    if not selected_topic:
        raise ValueError("请先选择一个选题")
    if generated_topics and selected_topic not in generated_topics:
        raise ValueError("selected_topic 必须来自 generated_topics")

    return {"status": "topic_selected"}


# ============================================================================
# 阶段三：文章撰写
# ============================================================================


async def write_draft(state: AgentState) -> dict[str, object]:
    """
    根据选定的选题生成文章草稿。

    此节点可能在两种场景下被调用：
    1. 首次写稿 —— 选题刚被选定，review_feedback 为空
    2. 重新写稿 —— 审稿被驳回，携带有 review_feedback 修改意见

    两种场景由 LLM 服务内部根据 state 中的 review_feedback 自行区分处理。

    Args:
        state: 当前状态，必须包含 selected_topic

    Returns:
        包含 article_content 的增量字典，状态变为 waiting_for_review

    Raises:
        ValueError: selected_topic 为空时抛出
    """
    selected_topic = state.get("selected_topic", "").strip()
    if not selected_topic:
        raise ValueError("缺少 selected_topic，无法生成草稿")

    article_content = await llm_service.write_draft(state)
    article_url = save_article_markdown(_current_thread_id(state), article_content)

    return {
        "article_content": article_content,
        "article_url": article_url,
        "review_decision": "pending",  # 重置审稿决定，等待新的人工审核
        "status": "waiting_for_review",
    }


# ============================================================================
# 阶段四：人工审稿（中断点）
# ============================================================================


async def human_review_node(state: AgentState) -> dict[str, object]:
    """
    人工审稿中断点 —— 等待审核人对文章做出通过或驳回的决定。

    此节点同样配置了 interrupt_before，执行前 LangGraph 自动挂起。
    外部通过 API 提交 approve / reject 决定后，流程继续。

    校验规则：
    - review_decision 必须是 "approved" 或 "rejected"
    - 驳回时必须附带 review_feedback（说明驳回原因和修改要求）

    Args:
        state: 当前状态，必须包含有效的 review_decision

    Returns:
        更新 status 为 "review_approved" 或 "review_rejected"

    Raises:
        ValueError: review_decision 无效或驳回时缺少 review_feedback
    """
    decision = state.get("review_decision", "pending")

    if decision not in {"approved", "rejected"}:
        raise ValueError("请提交 approve 或 reject 审稿动作")
    if decision == "rejected" and not state.get("review_feedback", "").strip():
        raise ValueError("驳回时必须提供 review_feedback")

    status = "review_approved" if decision == "approved" else "review_rejected"
    return {"status": status}


# ============================================================================
# 阶段五：视觉提炼
# ============================================================================


async def extract_visuals(state: AgentState) -> dict[str, object]:
    """
    从最终通过的文章中提取需要配图的关键视觉点。

    此节点仅在审稿通过后执行，分析文章内容，识别出适合制作配图的
    概念、场景或数据，输出为配图描述列表。

    Args:
        state: 当前状态，必须包含已通过的 article_content

    Returns:
        包含 visual_points 的增量字典

    Raises:
        ValueError: article_content 为空时抛出
    """
    article_content = state.get("article_content", "").strip()
    if not article_content:
        raise ValueError("缺少 article_content，无法提炼视觉点")

    visual_points = await llm_service.extract_visual_points(article_content)

    return {
        "visual_points": visual_points,
        "status": "visual_points_extracted",
    }


# ============================================================================
# 阶段六：图片生成
# ============================================================================


async def generate_images(state: AgentState) -> dict[str, object]:
    """
    根据配图描述列表生成文章配图。

    这是工作流的最后一个节点（紧接 END），每个 visual_point 对应生成一张图片，
    IMAGE_PROVIDER=auto 且已配置火山 API Key 时调用火山引擎真实生图；
    未配置 Key 或显式 IMAGE_PROVIDER=mock 时才返回 placehold.co 占位图 URL。

    Args:
        state: 当前状态，必须包含 visual_points

    Returns:
        包含 image_urls 的增量字典，状态变为 "completed"

    Raises:
        ValueError: visual_points 为空时抛出
    """
    visual_points = state.get("visual_points", [])
    if not visual_points:
        raise ValueError("缺少 visual_points，无法生成图片")

    image_urls = await image_service.generate_images(visual_points)
    assets = await persist_generated_assets(
        thread_id=_current_thread_id(state),
        article_content=state.get("article_content", ""),
        visual_points=visual_points,
        image_urls=image_urls,
    )

    return {
        "image_urls": assets["image_urls"],
        "image_source_urls": assets["image_source_urls"],
        "article_url": assets["article_url"],
        "visual_prompts_url": assets["visual_prompts_url"],
        "asset_manifest_url": assets["manifest_url"],
        "status": "completed",  # 终态，工作流至此结束
    }
