"""
工作流状态定义。

定义 LangGraph 工作流中所有节点共享的状态结构。状态在工作流的各个节点之间传递，
每个节点可以读写状态中的字段，LangGraph 会自动合并各节点的增量更新。
"""

from typing import Literal

from typing_extensions import NotRequired, TypedDict

# 审稿决定的联合类型：pending（待审核）/ approved（通过）/ rejected（驳回）
ReviewDecision = Literal["pending", "approved", "rejected"]


class AgentState(TypedDict):
    """
    AI 内容运营助手工作流的全局状态。

    继承自 TypedDict，LangGraph 使用此类型定义工作流图中流转的 state 结构。
    每个字段代表工作流某一阶段的输入或输出，节点通过增量更新修改部分字段。

    字段说明：
        topic_direction  (str)        - 用户输入的主题方向，如 "面向 Python 工程师的 AI Agent 实战"
        generated_topics (list[str])  - LLM 根据 topic_direction 生成的候选选题列表
        selected_topic   (str)        - 用户从 generated_topics 中选定的最终选题
        article_content  (str)        - LLM 生成的完整文章正文
        review_feedback  (str)        - 审稿人给出的反馈意见（驳回时必填）
        visual_points    (list[str])  - 从文章中提炼的可视化要点，用于生成配图
        image_urls       (list[str])  - 根据 visual_points 生成的文章配图 URL 列表
        status           (str)        - 当前工作流所处阶段，如 "started" / "waiting_for_topic_selection" / "completed"
        review_decision  (ReviewDecision) - 审稿决定：pending / approved / rejected，可选字段
    """

    topic_direction: str
    """用户提供的内容创作方向，是整个工作流的输入起点"""

    generated_topics: list[str]
    """LLM 根据 topic_direction 联想生成的 3~5 个具体选题"""

    selected_topic: str
    """用户在 generated_topics 中选择的最终选题，作为写稿阶段的输入"""

    article_content: str
    """LLM 生成的完整文章正文（Markdown 格式）"""

    review_feedback: str
    """人工审稿的反馈意见；通过时可为空，驳回时不能为空"""

    visual_points: list[str]
    """从文章中提取的需要配图的关键概念或场景，每个元素是一个配图描述"""

    image_urls: list[str]
    """根据 visual_points 生成的图片 URL 列表，与 visual_points 一一对应"""

    status: str
    """工作流当前阶段标识，用于前端展示进度条或状态标签"""

    review_decision: NotRequired[ReviewDecision]
    """审稿决定，NotRequired 表示该字段在状态初始化时可以不存在"""

    thread_id: NotRequired[str]
    """工作流线程 ID，用于本地资产落盘目录命名"""

    article_url: NotRequired[str]
    """本地保存的文章 Markdown 静态访问 URL"""

    visual_prompts_url: NotRequired[str]
    """本地保存的配图文案 JSON 静态访问 URL"""

    asset_manifest_url: NotRequired[str]
    """本地保存的资产清单 JSON 静态访问 URL"""

    image_source_urls: NotRequired[list[str]]
    """图片生成服务返回的原始远程 URL，便于排查和追溯"""
