"""
Mock LLM 服务。

在 MOCK_MODE=True 时替代真实的 LLM API 调用，返回预设的模拟数据。
目的是让开发者在没有 API Key 或数据库的情况下也能跑通完整的工作流链路。
"""

from app.graph.state import AgentState


class MockLLMService:
    """
    模拟的大语言模型服务。

    所有方法均返回硬编码的示例数据，不依赖外部 API。
    每个方法的签名与真实服务保持一致，确保替换时无需修改调用方代码。

    使用方式：
        service = MockLLMService()
        topics = await service.plan_topics("AI Agent")
        draft = await service.write_draft(state)
    """

    async def plan_topics(self, topic_direction: str) -> list[str]:
        """
        根据用户输入的主题方向，生成候选选题列表。

        Args:
            topic_direction: 用户输入的主题方向描述（Mock 模式下不使用）

        Returns:
            固定的三个候选选题，始终返回相同结果
        """
        _ = topic_direction  # 接受参数但不使用，满足接口一致性
        return ["LangGraph入门", "AI Agent实战", "Python高并发"]

    async def write_draft(self, state: AgentState) -> str:
        """
        根据选定的选题和审稿反馈生成文章草稿。

        - 首次生成时（无审稿反馈），返回完整的模板文章
        - 重新生成时（有审稿反馈），在原文前加上"已修改"标记，
          并在末尾附上对反馈意见的回应说明

        Args:
            state: 工作流当前状态，从中读取 selected_topic 和 review_feedback

        Returns:
            生成的 Markdown 格式文章正文
        """
        selected_topic = state.get("selected_topic") or "未选择主题"
        feedback = state.get("review_feedback", "").strip()

        # 如果有审稿反馈，在文章开头添加修改标记
        prefix = "【根据意见已修改】\n\n" if feedback else ""
        # 如果有审稿反馈，在文章末尾添加反馈回应
        feedback_note = f"\n\n审稿意见处理：本版已重点回应 [{feedback}]。" if feedback else ""

        # 模板文章正文：模拟一篇结构完整的技术文章
        body = f"""
{selected_topic} 是教育培训公司内容运营中非常适合持续深挖的技术主题。它既能帮助初学者建立清晰的知识框架，也能让有经验的开发者把零散实践整理成可复用的方法论。本文会从业务场景、核心概念、工程落地和常见误区四个角度展开。

首先，技术文章不能只罗列 API。一个好的选题应该从读者的真实问题出发，例如为什么需要工作流编排、怎样让 AI Agent 的执行过程可观察、以及如何在失败后恢复任务。围绕这些问题组织内容，读者会更容易把知识迁移到自己的项目中。

其次，工程实现要强调边界。以 AI 内容生产为例，选题、写稿、审稿、生成视觉素材分别属于不同阶段。每个阶段都有明确输入和输出，状态在阶段之间流转，人工审核则作为关键控制点介入。这样的设计比单次大模型调用更稳定，也更适合企业内部协作。

第三，异步后端服务需要关注持久化。长流程任务可能被人工暂停数小时甚至数天，如果只依赖内存状态，服务重启后就会丢失上下文。把 checkpoint 写入 PostgreSQL 后，系统可以用 thread_id 找回流程进度，并从中断点继续执行。

最后，团队在落地时应先用 Mock 服务跑通主链路，再替换真实模型和图片生成服务。这样可以把工作流、接口协议、状态恢复和异常处理先验证清楚，减少调试成本。
""".strip()
        return f"{prefix}{body}{feedback_note}"

    async def extract_visual_points(self, article_content: str) -> list[str]:
        """
        从文章内容中提炼需要配图的关键视觉点。

        Args:
            article_content: 文章正文（Mock 模式下不使用）

        Returns:
            固定的三个配图描述：封面图、状态机图、审核节点示意
        """
        _ = article_content  # 接受参数但不使用，满足接口一致性
        return [
            "封面图：AI 内容运营助手的工作流总览",
            "配图一：选题、写稿、审稿、出图四阶段状态机",
            "配图二：Human-in-the-loop 审核节点示意",
        ]
