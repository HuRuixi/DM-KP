"""Pydantic 结构化模型。

用于从 LLM 输出中抽取设定、事实、规则、违规与图片提示词等结构化信息。
"""

from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class Character(BaseModel):
    """故事人物。"""

    name: str = Field(..., description="人物姓名")
    aliases: List[str] = Field(default_factory=list, description="别名/称号")
    species: str = Field(default="人类", description="种族或身份类别，例如：人类、蚀雾者、精灵")
    status: Literal["存活", "死亡", "失踪", "未知"] = Field(default="存活", description="当前生命状态")
    abilities: List[str] = Field(default_factory=list, description="能力、技能或特长")
    goals: List[str] = Field(default_factory=list, description="当前目标/动机，驱动人物行动")
    affiliations: List[str] = Field(default_factory=list, description="所属组织、阵营或关系")
    description: str = Field(default="", description="人物简要描述")


class WorldRule(BaseModel):
    """世界观规则。"""

    description: str = Field(..., description="规则描述")
    scope: str = Field(default="全局", description="规则适用范围，例如：全局、上城区、某个种族")
    exceptions: List[str] = Field(default_factory=list, description="规则例外情况")


class Location(BaseModel):
    """地点。"""

    name: str = Field(..., description="地点名称")
    description: str = Field(default="", description="地点描述")
    properties: List[str] = Field(default_factory=list, description="地点特性，例如：夜晚危险、禁止通行")


class Event(BaseModel):
    """故事中发生的事件。"""

    description: str = Field(..., description="事件描述")
    chapter: Optional[str] = Field(default=None, description="章节或时间点标记")
    time: Optional[str] = Field(default=None, description="时间描述，例如：第三章、夜晚、三年前")
    location: Optional[str] = Field(default=None, description="事件发生地点")
    participants: List[str] = Field(default_factory=list, description="参与人物名称")
    effects: List[str] = Field(default_factory=list, description="事件造成的影响，例如：X 死亡、Y 获得能力")


class Setting(BaseModel):
    """故事设定。"""

    title: str = Field(default="未命名设定", description="设定标题")
    genre: str = Field(default="", description="题材/类型")
    summary: str = Field(default="", description="设定简介")
    world_rules: List[WorldRule] = Field(default_factory=list, description="世界观规则列表")
    characters: List[Character] = Field(default_factory=list, description="人物列表")
    locations: List[Location] = Field(default_factory=list, description="地点列表")
    plot_outline: List[str] = Field(default_factory=list, description="剧情梗概要点")


class Violation(BaseModel):
    """校验发现的违规项。"""

    type: str = Field(..., description="违规类型，例如：角色一致性、能力边界、时间线")
    description: str = Field(..., description="违规描述")
    severity: Literal["严重", "中等", "轻微"] = Field(default="中等", description="严重程度")
    suggestion: str = Field(default="", description="修改建议")
    related_entities: List[str] = Field(default_factory=list, description="相关实体名称")


class ImagePrompt(BaseModel):
    """文生图提示词。"""

    prompt: str = Field(..., description="正向提示词，可直接用于 GPT-Image 或 Midjourney")
    negative_prompt: str = Field(default="", description="反向提示词（Midjourney 可忽略）")
    target_model: Literal["midjourney", "gpt-image"] = Field(default="midjourney", description="目标文生图模型")
    aspect_ratio: str = Field(default="16:9", description="画面比例，例如：16:9、9:16、1:1")
    style_notes: str = Field(default="", description="风格说明，例如：赛博朋克、暗黑奇幻、概念艺术")


class ContinuationResult(BaseModel):
    """续写/优化结果。"""

    text: str = Field(..., description="生成的文本")
    violations: List[Violation] = Field(default_factory=list, description="校验发现的违规项")
    iterations: int = Field(default=1, description="Reflection 迭代次数")
    is_valid: bool = Field(default=True, description="最终是否通过校验")


class ResearchBrief(BaseModel):
    """ResearchAgent 生成的知识简报。"""

    topic: str = Field(default="", description="调研主题")
    search_queries: List[str] = Field(default_factory=list, description="实际使用的搜索词")
    facts: List[str] = Field(default_factory=list, description="硬核知识点")
    real_world_prototypes: List[str] = Field(default_factory=list, description="现实原型参考")
    sources: List[str] = Field(default_factory=list, description="来源链接")


class PlotOutline(BaseModel):
    """PlotAgent 生成的情节与风格纲要。"""

    plot_direction: str = Field(default="", description="情节走向说明")
    style_notes: str = Field(default="", description="风格编排建议")
    scene_beats: List[str] = Field(default_factory=list, description="场景节拍/关键节点")
    characters_involved: List[str] = Field(default_factory=list, description="涉及人物")


class RedteamIssue(BaseModel):
    """RedteamAgent 挑出的单个问题。"""

    aspect: str = Field(default="", description="问题类别，例如：逻辑、设定一致性、人物、节奏、文风")
    description: str = Field(default="", description="问题描述")
    suggestion: str = Field(default="", description="可操作的修改建议")


class RedteamReport(BaseModel):
    """RedteamAgent 的审稿报告：结合用户打回意见挑刺并给出修改方案。"""

    issues: List[RedteamIssue] = Field(default_factory=list, description="挑出的问题列表")
    revision_plan: str = Field(default="", description="总体修改方案，供 LanguageAgent 按图施工")
    user_feedback: str = Field(default="", description="触发本次审稿的用户打回意见")


class EditorReview(BaseModel):
    """集群审议：单个编辑 Agent 从特定角度给出的审阅意见。"""

    editor_role: str = Field(default="", description="编辑角色，例如：情节结构编辑")
    aspect: str = Field(default="", description="审阅角度，例如：情节与结构")
    overall_assessment: str = Field(default="", description="该角度的总体评价")
    score: int = Field(default=0, ge=0, le=10, description="该角度评分（1-10，10 为最佳，0 为未评分）")
    strengths: List[str] = Field(default_factory=list, description="该角度发现的优点")
    issues: List[RedteamIssue] = Field(default_factory=list, description="该角度发现的问题与建议")


class CouncilReport(BaseModel):
    """集群审议：聚合各编辑审阅意见后的综合评价报告（可缓存用作改写指导）。"""

    overall_assessment: str = Field(default="", description="综合评价")
    overall_score: int = Field(default=0, ge=0, le=10, description="综合评分（1-10，10 为最佳，0 为未评分）")
    key_strengths: List[str] = Field(default_factory=list, description="跨编辑共识的关键优点")
    prioritized_issues: List[RedteamIssue] = Field(default_factory=list, description="按优先级排序的最需解决问题")
    revision_guidance: str = Field(default="", description="改写指导：面向改稿人的可执行修改清单")
    editor_reviews: List[EditorReview] = Field(default_factory=list, description="各编辑的审阅意见原文")


class CollaborativeWritingResult(BaseModel):
    """三智能体协作写作结果。"""

    research_brief: ResearchBrief = Field(default_factory=ResearchBrief, description="知识简报")
    plot_outline: PlotOutline = Field(default_factory=PlotOutline, description="情节与风格纲要")
    draft_text: str = Field(default="", description="LanguageAgent 润色后的最终成文")
    violations: List[Violation] = Field(default_factory=list, description="符号逻辑校验报告")
    iterations: int = Field(default=1, description="流水线迭代次数")
    is_valid: bool = Field(default=True, description="最终是否通过校验")
    user_background: str = Field(default="", description="用户编辑补充的背景说明")
    user_plot_guidance: str = Field(default="", description="用户编辑补充的情节导引")
    redteam_report: Optional[RedteamReport] = Field(default=None, description="最近一次 Redteam 审稿报告（未打回则为 None）")
    revision_count: int = Field(default=0, description="Redteam 打回修改轮数")


class StateChange(BaseModel):
    """世界推演：单个确定性状态补丁。"""

    character: str = Field(..., description="状态发生变更的人物名称")
    change_type: Literal["set_status", "add_ability", "remove_ability", "add_goal", "remove_goal"] = Field(
        ..., description="变更类型"
    )
    value: str = Field(..., description="变更值，例如：死亡、雾中隐身、为族人复仇")


class SceneBeat(BaseModel):
    """世界推演：一个场景节拍候选（事件 + 状态补丁 + 戏剧性自评分）。"""

    event: Event = Field(..., description="本拍发生的事件")
    state_changes: List[StateChange] = Field(default_factory=list, description="本拍导致的状态补丁")
    dramatic_score: int = Field(default=5, ge=0, le=10, description="戏剧性/推进力自评分（1-10，10 为最佳）")
    rationale: str = Field(default="", description="评分理由")
    adversary_move: str = Field(
        default="", description="本拍耦合触发的对立势力/反派侧幕后反制或暗流演进（无对立势力时留空）"
    )


class SceneBeatProposal(BaseModel):
    """世界推演：一步之内提议的候选节拍集合（structured_output 容器）。"""

    beats: List[SceneBeat] = Field(default_factory=list, description="候选场景节拍列表")


class SimulationResult(BaseModel):
    """世界推演结果：终选世界线的节拍轨迹与剪枝统计。"""

    beats: List[SceneBeat] = Field(default_factory=list, description="终选轨迹的场景节拍（按时间顺序）")
    depth: int = Field(default=0, description="实际推演步数")
    lines_explored: int = Field(default=0, description="探索过的世界线总数")
    lines_pruned: int = Field(default=0, description="被剪枝的世界线/候选总数")
    adversary_clocks: List[dict] = Field(
        default_factory=list, description="终选世界线结束时的反派/势力时钟快照"
    )
    observable_trajectory: str = Field(
        default="", description="终选世界线的低维状态延迟轨迹观测摘要"
    )
    phase_pacer: Optional[dict] = Field(
        default=None, description="终选世界线的相变节拍状态快照（测试特性）"
    )

    def to_context(self) -> str:
        """格式化为可注入 PlotAgent 的推演轨迹文本。"""
        if not self.beats:
            return ""
        lines = []
        for i, beat in enumerate(self.beats, 1):
            changes = "；".join(
                f"{c.character} {c.change_type}={c.value}" for c in beat.state_changes
            ) or "无"
            participants = "、".join(beat.event.participants) or "未指明"
            move_suffix = f"｜暗流/反制：{beat.adversary_move.strip()}" if beat.adversary_move.strip() else ""
            lines.append(
                f"第{i}拍（评分 {beat.dramatic_score}/10）：{beat.event.description}"
                f"｜参与者：{participants}｜状态变更：{changes}{move_suffix}"
            )
        text = "【世界推演轨迹】\n" + "\n".join(lines)
        if self.observable_trajectory.strip():
            text += f"\n\n{self.observable_trajectory.strip()}"
        return text


class CoCreationTurn(BaseModel):
    """共创续写的一轮：用户走向提示 → 三智能体成文 → 用户可编辑。"""

    turn_index: int = Field(..., description="轮次序号（从 1 开始）")
    user_prompt: str = Field(default="", description="用户输入的走向提示词")
    generated_text: str = Field(default="", description="三智能体生成的文段原文")
    edited_text: str = Field(default="", description="用户编辑后的文段；为空表示未编辑")
    violations: List[Violation] = Field(default_factory=list, description="该轮成文的符号逻辑校验结果")
    created_at: str = Field(default="", description="生成时间")
    edited_at: str = Field(default="", description="最近编辑时间")

    @property
    def is_edited(self) -> bool:
        """用户是否编辑过本轮文段。"""
        return bool(self.edited_text.strip())

    @property
    def final_text(self) -> str:
        """最终文段：用户编辑版优先，否则用生成原文。"""
        return self.edited_text if self.is_edited else self.generated_text


class ReferenceWork(BaseModel):
    """同人模式：参考的原著作品设定（仅作创作上下文，不参与符号校验）。"""

    title: str = Field(default="", description="原著标题")
    author: str = Field(default="", description="作者或出处")
    genre: str = Field(default="", description="题材类型")
    summary: str = Field(default="", description="剧情梗概")
    characters: List[Character] = Field(default_factory=list, description="主要人物")
    world_rules: List[WorldRule] = Field(default_factory=list, description="世界观规则")
    tone: str = Field(default="", description="风格/情感基调")
    sources: List[str] = Field(default_factory=list, description="检索来源链接")


class WritingStyleSkill(BaseModel):
    """二重身：从文档蒸馏出的写作风格技能（仅作创作上下文注入）。"""

    author: str = Field(default="", description="作者名或自定义标签（如「我的风格」）")
    style_summary: str = Field(default="", description="风格总体描述")
    language_traits: List[str] = Field(default_factory=list, description="语言特征（用词、修辞、意象）")
    narrative_prefs: List[str] = Field(default_factory=list, description="叙事偏好（人称、视角、节奏）")
    sentence_rhythm: str = Field(default="", description="句式节奏特征")
    tone: str = Field(default="", description="情感基调")
    vocabulary: List[str] = Field(default_factory=list, description="标志性词汇/句式")
    exemplar_snippets: List[str] = Field(default_factory=list, description="风格示例片段（原文摘录）")
    source_note: str = Field(default="", description="来源说明（文档名/蒸馏时间）")
