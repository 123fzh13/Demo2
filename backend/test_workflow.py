"""
工作流分阶段测试脚本。

无需启动 HTTP 服务、无需数据库、无需 LLM API Key，
直接使用 Mock 模式（InMemorySaver + MockLLMService + MockImageService）
逐步验证工作流在各个阶段的执行情况。

运行方式：
    cd backend
    python test_workflow.py
"""

import asyncio
import sys

from langgraph.checkpoint.memory import InMemorySaver

from app.graph.workflow import build_workflow

# 强制使用 UTF-8 输出，避免 Windows GBK 终端编码问题
sys.stdout.reconfigure(encoding="utf-8")


def _config(thread_id: str) -> dict:
    """构建 LangGraph 运行配置。"""
    return {"configurable": {"thread_id": thread_id}}


def _print_state(label: str, state: dict) -> None:
    """格式化打印状态，方便观察每个阶段的输出。"""
    print(f"\n{'='*60}")
    print(f"  {label}")
    print(f"{'='*60}")
    for key, value in state.items():
        v = repr(value)
        # 长字符串截断显示
        if len(v) > 120:
            v = v[:120] + "..."
        print(f"  {key:20s}: {v}")
    print()


async def _run_until_interrupt(graph, graph_input, config):
    """执行工作流直到遇到中断点或结束。"""
    async for event in graph.astream(
        graph_input, config=config, stream_mode="updates"
    ):
        node_name = list(event.keys())[0]
        print(f"  [node done] -> {node_name}")


async def test_stage_1_start_workflow(graph, thread_id):
    """
    阶段一：启动工作流 -> 生成候选选题 -> 中断在人工选题

    预期结果：
    - plan_topics 节点执行完成
    - 工作流在 human_selection_node 前挂起
    - state 包含 generated_topics，不再有下一个节点在执行
    """
    print("\n" + "=" * 60)
    print("  Stage 1: Start workflow - Topic planning")
    print("=" * 60)

    config = _config(thread_id)
    initial_state = {
        "topic_direction": "面向Python工程师的AI Agent实战",
        "generated_topics": [],
        "selected_topic": "",
        "article_content": "",
        "review_feedback": "",
        "visual_points": [],
        "image_urls": [],
        "review_decision": "pending",
        "status": "started",
    }

    print("\n  -> Submit topic_direction, starting workflow...")
    await _run_until_interrupt(graph, initial_state, config)

    snapshot = await graph.aget_state(config)
    state = dict(snapshot.values)
    next_nodes = list(snapshot.next or ())

    _print_state("Stage 1 Result", state)
    print(f"  next nodes: {next_nodes}")

    # ---- 断言 ----
    assert state["status"] == "waiting_for_topic_selection", (
        f"status should be waiting_for_topic_selection, got {state['status']}"
    )
    assert len(state["generated_topics"]) > 0, "should generate at least one topic"
    assert next_nodes == ["human_selection_node"], (
        f"should interrupt at human_selection_node, got next={next_nodes}"
    )
    print("  [PASS] Stage 1: Topics generated, waiting for human selection\n")
    return state


async def test_stage_2_select_topic(graph, thread_id):
    """
    阶段二：人工选定选题 -> 生成文章草稿 -> 中断在人工审稿

    预期结果：
    - human_selection_node 校验通过
    - write_draft 节点执行完成
    - 工作流在 human_review_node 前挂起
    - state 包含完整的 article_content
    """
    print("\n" + "=" * 60)
    print("  Stage 2: Select topic - Write draft")
    print("=" * 60)

    config = _config(thread_id)

    # 获取当前快照，确认停在选题断点
    snapshot = await graph.aget_state(config)
    state_before = dict(snapshot.values)
    print(f"\n  Topic list: {state_before['generated_topics']}")
    selected_topic = state_before["generated_topics"][0]
    print(f"  -> Select first topic: \"{selected_topic}\"")

    # 通过 aupdate_state 注入人工选择
    print("  -> Inject selected_topic, resume from after plan_topics...")
    resume_config = await graph.aupdate_state(
        config,
        {"selected_topic": selected_topic, "status": "topic_selected_by_human"},
        as_node="plan_topics",
    )

    # 继续执行到下一个中断点
    await _run_until_interrupt(graph, None, resume_config)

    snapshot = await graph.aget_state(config)
    state = dict(snapshot.values)
    next_nodes = list(snapshot.next or ())

    _print_state("Stage 2 Result", state)
    print(f"  next nodes: {next_nodes}")

    # ---- 断言 ----
    assert state["selected_topic"] == selected_topic, "selected_topic should be set"
    assert len(state["article_content"]) > 0, "article should be generated"
    assert state["status"] == "waiting_for_review", (
        f"status should be waiting_for_review, got {state['status']}"
    )
    assert next_nodes == ["human_review_node"], (
        f"should interrupt at human_review_node, got next={next_nodes}"
    )
    print("  [PASS] Stage 2: Article generated, waiting for human review\n")
    return state


async def test_stage_3_reject_review(graph, thread_id):
    """
    阶段三：驳回审稿 -> 回到写稿阶段 -> 根据反馈重新生成

    预期结果：
    - human_review_node 校验驳回条件
    - write_draft 重新执行（携带 review_feedback）
    - 工作流再次在 human_review_node 前挂起
    - 新文章包含对反馈的回应
    """
    print("\n" + "=" * 60)
    print("  Stage 3: Reject review - Rewrite draft")
    print("=" * 60)

    config = _config(thread_id)

    snapshot = await graph.aget_state(config)
    old_article = snapshot.values.get("article_content", "")

    feedback = "请增加代码示例和实战案例"
    print(f"\n  -> Submit rejection feedback: \"{feedback}\"")

    # 注入驳回决定到 write_draft 输出之后
    resume_config = await graph.aupdate_state(
        config,
        {
            "review_decision": "rejected",
            "review_feedback": feedback,
            "status": "review_rejected_by_human",
        },
        as_node="write_draft",
    )

    await _run_until_interrupt(graph, None, resume_config)

    snapshot = await graph.aget_state(config)
    state = dict(snapshot.values)
    next_nodes = list(snapshot.next or ())

    _print_state("Stage 3 Result", state)
    print(f"  review_feedback       : {state['review_feedback']}")
    print(f"  next nodes            : {next_nodes}")

    # ---- 断言 ----
    assert state["review_decision"] == "pending", (
        "after reject, review_decision should reset to pending"
    )
    assert state["status"] == "waiting_for_review", "should wait for review again"
    # 新文章不应和旧文章完全相同（说明确实重新生成了）
    assert state["article_content"] != old_article, (
        "after reject, article content should change"
    )
    assert "【根据意见已修改】" in state["article_content"], (
        "article should contain revision marker"
    )
    assert next_nodes == ["human_review_node"], (
        f"should interrupt at human_review_node again, got next={next_nodes}"
    )
    print("  [PASS] Stage 3: Draft rewritten based on feedback\n")
    return state


async def test_stage_4_approve_and_complete(graph, thread_id):
    """
    阶段四：通过审稿 -> 提炼配图 -> 生成图片 -> 工作流结束

    预期结果：
    - human_review_node 校验通过条件
    - extract_visuals 节点执行
    - generate_images 节点执行
    - 工作流到达 END，next 为空
    - state 包含 visual_points 和 image_urls
    """
    print("\n" + "=" * 60)
    print("  Stage 4: Approve review - Generate images - Complete")
    print("=" * 60)

    config = _config(thread_id)

    print("\n  -> Submit approval...")
    resume_config = await graph.aupdate_state(
        config,
        {
            "review_decision": "approved",
            "review_feedback": "修改到位，可以发布",
            "status": "review_approved_by_human",
        },
        as_node="write_draft",
    )

    await _run_until_interrupt(graph, None, resume_config)

    snapshot = await graph.aget_state(config)
    state = dict(snapshot.values)
    next_nodes = list(snapshot.next or ())

    _print_state("Stage 4 Result (final state)", state)
    print(f"  image_urls             : {state['image_urls']}")
    print(f"  next nodes             : {next_nodes}")
    print(f"  is_completed           : {not next_nodes}")

    # ---- 断言 ----
    assert state["review_decision"] == "approved", "review_decision should be approved"
    assert len(state["visual_points"]) > 0, "should extract visual points"
    assert len(state["image_urls"]) > 0, "should generate image URLs"
    assert len(state["image_urls"]) == len(state["visual_points"]), (
        "image_urls count should match visual_points count"
    )
    assert state["status"] == "completed", (
        f"final status should be completed, got {state['status']}"
    )
    assert next_nodes == [], (
        f"workflow should be done (next=[]), got next={next_nodes}"
    )
    print("  [PASS] Stage 4: Workflow completed successfully!\n")
    return state


async def main():
    print("=" * 60)
    print("  AI Content Ops Assistant - Staged Workflow Test")
    print("  Mode: MOCK (InMemorySaver + MockLLM + MockImage)")
    print("=" * 60)

    # 创建一个工作流实例，所有阶段共享同一个 thread_id
    graph = build_workflow(InMemorySaver())
    thread_id = "test-thread-001"
    print(f"\n  thread_id: {thread_id}")

    try:
        # ---- 阶段一：启动 -> 选题规划 -> 中断 ----
        await test_stage_1_start_workflow(graph, thread_id)

        # ---- 阶段二：选题 -> 写稿 -> 中断 ----
        await test_stage_2_select_topic(graph, thread_id)

        # ---- 阶段三：驳回 -> 重新写稿 -> 中断 ----
        await test_stage_3_reject_review(graph, thread_id)

        # ---- 阶段四：通过 -> 出图 -> 结束 ----
        await test_stage_4_approve_and_complete(graph, thread_id)

        print("=" * 60)
        print("  ALL 4 STAGES PASSED! Workflow logic is correct.")
        print("=" * 60)

    except AssertionError as e:
        print(f"\n  [FAIL] Assertion error: {e}")
        raise
    except Exception as e:
        print(f"\n  [FAIL] {type(e).__name__}: {e}")
        raise


if __name__ == "__main__":
    asyncio.run(main())
