"""
LangGraph 工作流图定义。

构建 AI 内容运营助手的完整工作流图，定义了节点（node）、边（edge）、
条件分支（conditional edge）以及人工中断点（interrupt_before）。

工作流结构（6 个节点 + 2 个中断点 + 1 个条件分支）：

    START
      │
      ▼
  ┌─────────────┐
  │ plan_topics │  ← LLM 生成候选选题
  └──────┬──────┘
         │
    ═════╧═════  interrupt_before（等待人工选题）
         ▼
  ┌──────────────────────┐
  │ human_selection_node │  ← 校验选题有效性
  └──────────┬───────────┘
             │
             ▼
  ┌──────────────┐
  │ write_draft  │  ← LLM 撰写文章草稿
  └──────┬───────┘
         │
    ═════╧═════  interrupt_before（等待人工审稿）
         ▼
  ┌─────────────────────┐
  │ human_review_node   │  ← 校验审核决定
  └──────────┬──────────┘
         │
         ├── approved ──► extract_visuals  ← LLM 提炼配图要点
         │                      │
         │                      ▼
         │               generate_images  ← 生成文章配图
         │                      │
         │                      ▼
         │                     END
         │
         └── rejected ──► write_draft（回到写稿节点，携带 review_feedback）

关键技术点：
- interrupt_before 让 LangGraph 在执行指定节点前挂起，等待 API 调用
- checkpointer 持久化每个节点执行后的状态快照，支持断点续跑
- 条件边 route_after_review 根据审稿决定选择不同路径
"""

from typing import Any, Literal
 
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.graph.nodes.content import (
    extract_visuals,
    generate_images,
    human_review_node,
    human_selection_node,
    plan_topics,
    write_draft,
)
from app.graph.state import AgentState

# 条件边的路由决策类型：approved 进入出图流程，rejected 回到写稿节点
RouteDecision = Literal["approved", "rejected"]


def route_after_review(state: AgentState) -> RouteDecision:
    """
    审稿后的路由决策函数。

    这是 add_conditional_edges 的回调函数，LangGraph 在 human_review_node
    执行完成后调用此函数，根据返回的字符串决定下一个节点。

    Args:
        state: 当前工作流状态，从中读取 review_decision

    Returns:
        "approved"  → 进入 extract_visuals → generate_images → END
        "rejected"  → 回到 write_draft，携带修改意见重新生成文章
    """
    return "approved" if state.get("review_decision") == "approved" else "rejected"


def build_workflow(checkpointer: Any) -> CompiledStateGraph:
    """
    构建并编译工作流图。

    这是整个应用的核心工厂函数，根据传入的 checkpointer 创建可执行的
    工作流图。main.py 的 lifespan 中调用此函数。

    构建步骤：
        1. 创建 StateGraph，指定 AgentState 作为全局状态类型
        2. 注册 6 个节点及其处理函数
        3. 连接节点之间的边（线性流程 + 条件分支）
        4. 调用 compile()，传入 checkpointer 和 interrupt_before 配置

    Args:
        checkpointer: LangGraph 检查点实例，用于持久化工作流状态。
            - MOCK_MODE 时为 InMemorySaver（内存存储）
            - 非 MOCK_MODE 时为 AsyncPostgresSaver（PostgreSQL 存储）

    Returns:
        CompiledStateGraph: 编译后的工作流图，可用于 astream() 执行
    """
    # 步骤 1：创建状态图，指定泛型状态类型
    graph = StateGraph(AgentState)

    # 步骤 2：注册所有节点
    # 每个节点名对应一个异步处理函数，接收 AgentState 返回增量 dict
    graph.add_node("plan_topics", plan_topics)
    graph.add_node("human_selection_node", human_selection_node)
    graph.add_node("write_draft", write_draft)
    graph.add_node("human_review_node", human_review_node)
    graph.add_node("extract_visuals", extract_visuals)
    graph.add_node("generate_images", generate_images)

    # 步骤 3：连接节点之间的边

    # ---- 线性边：固定顺序流转 ----
    graph.add_edge(START, "plan_topics")                  # 入口：用户提交主题方向
    graph.add_edge("plan_topics", "human_selection_node")  # 选题生成 → 人工选择
    graph.add_edge("human_selection_node", "write_draft")  # 选题确认 → 写稿
    graph.add_edge("write_draft", "human_review_node")     # 写稿完成 → 人工审稿

    # ---- 条件边：审稿后根据决策分支 ----
    # route_after_review 返回 "approved" 或 "rejected"
    # 映射表决定每个返回值对应的目标节点
    graph.add_conditional_edges(
        "human_review_node",
        route_after_review,
        {
            "approved": "extract_visuals",  # 通过 → 进入出图流程
            "rejected": "write_draft",      # 驳回 → 回到写稿节点重新生成
        },
    )

    # ---- 线性边：出图流程（仅在审核通过后执行） ----
    graph.add_edge("extract_visuals", "generate_images")  # 提炼要点 → 生成图片
    graph.add_edge("generate_images", END)                # 图片生成完成 → 工作流结束

    # 步骤 4：编译工作流图
    # checkpointer: 每个节点执行后自动保存状态快照，支持断点恢复
    # interrupt_before: 在执行 human_selection_node 和 human_review_node 之前挂起，
    #                    等待 API 调用 aupdate_state() 填入人工决策数据
    return graph.compile(
        checkpointer=checkpointer,
        interrupt_before=["human_selection_node", "human_review_node"],
    )
