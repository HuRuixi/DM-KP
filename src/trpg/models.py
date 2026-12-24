"""TRPG 数据模型：角色卡、人设、角色表、检定、会话消息与 DM 补丁。

角色卡借鉴 SillyTavern v2 精简版：分层字段 + 角色级提示词覆盖 +
talkativeness 发言权重 + depth_prompt 角色注 + 可选通用角色表。
"""

import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from writing_assistant import AdversaryClock, AdversaryUpdate, ObservableSnapshot, PhasePacerState, WorldWiki


def _short_id() -> str:
    """生成 8 位短 ID。"""
    return uuid.uuid4().hex[:8]


# -------------------- 角色表与检定模型 --------------------
class Resource(BaseModel):
    """可消耗资源（如 HP / MP / SAN / LUCK）。"""

    current: int = 0
    max: int = 0


class CharacterSheet(BaseModel):
    """通用轻量角色表，适配 CoC 7e / D&D 5e-lite / Freeform。"""

    name: str = Field(..., description="角色名")
    ruleset: str = Field(default="freeform", description="所属规则集 ID")
    attributes: Dict[str, int] = Field(default_factory=dict, description="基础属性")
    skills: Dict[str, int] = Field(default_factory=dict, description="技能值或加值")
    resources: Dict[str, Resource] = Field(default_factory=dict, description="资源（HP/MP/SAN/LUCK 等）")
    derived: Dict[str, int] = Field(default_factory=dict, description="衍生数值（AC/先攻/熟练加值/MOV 等）")
    inventory: List[str] = Field(default_factory=list, description="随身物品")
    conditions: List[str] = Field(default_factory=list, description="当前状态（如 濒死/昏迷/临时疯狂/死亡）")
    notes: str = Field(default="", description="角色备注")


CheckKind = Literal["skill", "attribute", "save", "attack", "sanity", "luck", "damage", "custom"]
CheckDifficulty = Literal["regular", "hard", "extreme"]
CheckAdvantage = Literal["none", "advantage", "disadvantage", "bonus", "penalty"]
CheckOutcome = Literal["critical", "extreme", "hard", "success", "failure", "fumble"]
SessionPhase = Literal["idle", "awaiting_roll", "ended"]
GateMode = Literal["soft", "strict"]
CharacterKind = Literal["pc", "companion", "npc", "any"]


class MemoryEntry(BaseModel):
    """结构化长期记忆条目（持久化于 session.json，供长期记忆检索器召回）。"""

    id: str = Field(default_factory=_short_id, description="记忆条目短 ID")
    round_start: int = Field(default=0, description="起始回合")
    round_end: int = Field(default=0, description="结束回合")
    kind: Literal["summary", "fact", "event", "clue", "correction", "check"] = Field(
        default="event", description="记忆类别"
    )
    content: str = Field(default="", description="记忆内容")
    entities: List[str] = Field(default_factory=list, description="关联实体（角色/地点/物品）")
    keywords: List[str] = Field(default_factory=list, description="检索关键词")
    importance: float = Field(default=0.5, ge=0.0, le=1.0, description="重要度评分")
    created_at: str = Field(default_factory=lambda: datetime.now().isoformat(), description="创建时间")


class CheckRequest(BaseModel):
    """DM/KP 发起的一次检定请求。"""

    id: str = Field(default_factory=_short_id, description="检定唯一短 ID")
    actor: str = Field(..., description="检定角色名")
    kind: CheckKind = Field(default="skill", description="检定类型")
    target: str = Field(default="", description="技能/属性/武器/目标名")
    difficulty: CheckDifficulty = Field(default="regular", description="难度等级（CoC 用）")
    dc: Optional[int] = Field(default=None, description="目标难度 DC（D&D/自由跑团用）")
    modifier: int = Field(default=0, description="临时修正值")
    advantage: CheckAdvantage = Field(default="none", description="优劣势或奖惩骰")
    dice: Optional[str] = Field(default=None, description="伤害/自定义骰或 SAN 损失表达式（如 1/1d6）")
    reason: str = Field(default="", description="发起检定的原因说明")


class CheckResult(BaseModel):
    """一次检定的结算结果。"""

    request: CheckRequest
    rolls: List[int] = Field(default_factory=list)
    total: int = 0
    target_value: Optional[int] = None
    outcome: CheckOutcome = "failure"
    success: bool = False
    detail: str = ""
    applied: List[str] = Field(default_factory=list, description="自动写回角色表的副作用描述")


class SheetChange(BaseModel):
    """对角色表的确定性数值/状态变更。"""

    actor: str = Field(..., description="角色名")
    stat: str = Field(..., description="资源/属性/技能/物品/状态名（如 HP/SAN/conditions/inventory）")
    op: Literal["add", "set"] = Field(default="add", description="操作类型：增减或直接设置")
    value: str = Field(..., description="整数字符串或骰子表达式（如 -1d6 / +2 / 轻伤）")


class SceneInfo(BaseModel):
    """当前场景状态摘要。"""

    location: str = Field(default="", description="当前地点")
    time: str = Field(default="", description="当前时间")
    mood: str = Field(default="", description="当前氛围")


# -------------------- 角色卡、人设与消息 --------------------
class CharacterCard(BaseModel):
    """角色卡：制造一个角色 Agent 所需的全部人设素材（同时兼容统一角色库元数据）。"""

    id: str = Field(default="", description="角色库唯一 ID（留空时按角色名派生）")
    name: str = Field(..., description="角色名")
    kind: CharacterKind = Field(default="any", description="角色定位：pc / companion / npc / any")
    ruleset: str = Field(default="", description="关联规则集 ID（留空则自动跟随 sheet 或通用）")
    aliases: List[str] = Field(default_factory=list, description="别名/称号")
    species: str = Field(default="人类", description="种族/身份类别")
    status: str = Field(default="存活", description="生命状态：存活/死亡/失踪/未知")
    description: str = Field(default="", description="角色核心定义（外貌/背景/设定）")
    personality: str = Field(default="", description="性格一句话摘要")
    abilities: List[str] = Field(default_factory=list, description="能力/专长摘要")
    goals: List[str] = Field(default_factory=list, description="角色动机与目标")
    affiliations: List[str] = Field(default_factory=list, description="所属组织/阵营/关系")
    first_mes: str = Field(default="", description="开场白（作为会话中该角色首条消息）")
    mes_example: str = Field(default="", description="示例对话（<START> 分隔，{{char}}/{{user}} 宏）")
    system_prompt: str = Field(default="", description="角色级主提示词（留空用默认扮演指令）")
    post_history_instructions: str = Field(default="", description="史后指令（压在对话历史后的最终指令）")
    talkativeness: float = Field(default=0.5, ge=0.0, le=1.0, description="发言积极性（natural 调度掷骰阈值）")
    depth_prompt: str = Field(default="", description="角色注：注入到对话历史末尾前的提醒")
    tags: List[str] = Field(default_factory=list, description="标签（管理用）")
    sheet: Optional[CharacterSheet] = Field(default=None, description="可选角色表（PC/同伴战斗与检定用）")
    source_format: str = Field(default="manual", description="导入来源格式标记")
    updated_at: str = Field(default="", description="最近更新时间 ISO 字符串")


class Persona(BaseModel):
    """玩家人设（扮演模式）。"""

    name: str = Field(default="玩家", description="玩家角色名")
    description: str = Field(default="", description="玩家角色设定")
    sheet: Optional[CharacterSheet] = Field(default=None, description="玩家角色表")


class ChatMessage(BaseModel):
    """会话消息。kind 决定 prompt 中的角色映射与界面展示样式。"""

    id: str = Field(default_factory=_short_id, description="消息短 ID")
    name: str = Field(..., description="说话者名称（DM/角色名/玩家名/系统）")
    kind: Literal["dm", "user", "character", "system"] = Field(..., description="消息类型")
    content: str = Field(default="")
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())
    meta: Dict[str, Any] = Field(default_factory=dict, description="附加元数据（如检定结果卡片）")


# -------------------- DM 补丁与会话状态 --------------------
class StatePatch(BaseModel):
    """DM 输出的单个确定性状态补丁。"""

    target: str = Field(..., description="目标：角色名 / party / world 等")
    field: str = Field(..., description="字段：status/location/inventory/relationship/variable 等")
    value: str = Field(..., description="新值")


class SessionPatch(BaseModel):
    """DM 的结构化输出：旁白 + 状态补丁 + 角色表变更 + 检定请求 + 行动建议 + 场景。"""

    narration: str = Field(default="", description="本轮旁白叙述（不超过 400 字）")
    state_changes: List[StatePatch] = Field(default_factory=list, description="确定性状态补丁（仅声明实际变化）")
    sheet_changes: List[SheetChange] = Field(default_factory=list, description="确定性角色表变更")
    check_requests: List[CheckRequest] = Field(default_factory=list, description="需结算的检定请求")
    suggested_actions: List[str] = Field(default_factory=list, description="2-4 条玩家行动建议")
    scene: Optional[SceneInfo] = Field(default=None, description="场景信息更新")
    wiki_notes: str = Field(default="", description="需记入世界wiki的新设定/关键事件（无则留空）")
    adversary_updates: List[AdversaryUpdate] = Field(
        default_factory=list,
        description="对已登记幕后势力时钟的进度/警觉度/征兆调整（严禁虚空编造未登记势力）",
    )


class CampaignPrep(BaseModel):
    """DM/KP 开团前隐式备团产物：故事大纲 + 重点查阅的基础 Wiki 页 + 可选幕后势力时钟。"""

    outline: str = Field(
        default="",
        description="隐式故事大纲（核心矛盾、三幕/关键节点、关键NPC动机、线索分支与结局条件，500字以内）",
    )
    key_wiki_pages: List[str] = Field(
        default_factory=list,
        description="本次战役需要重点查阅的基础 Wiki 页面标题列表（2-5个）",
    )
    adversary_clocks: List[AdversaryClock] = Field(
        default_factory=list,
        description="0-2 个核心敌对势力或危机幕后时钟（必须源于战役背景/私密设定/Wiki，无明确敌对势力则留空）",
    )


class SessionState(BaseModel):
    """TRPG 会话状态。

    messages 与 wiki 不参与 session.json 序列化——分别持久化为
    messages.jsonl 与 wiki/ 目录（由 TRPGStore 处理）。
    所有新增字段均有默认值，保证旧版 session.json 向后兼容加载。
    """

    session_id: str = ""
    title: str = Field(default="未命名冒险", description="冒险标题")
    scenario: str = Field(default="", description="战役场景设定")
    mode: Literal["扮演", "导演"] = Field(default="扮演", description="玩家扮演角色 或 纯导演观战")
    persona: Persona = Field(default_factory=Persona)
    characters: List[CharacterCard] = Field(default_factory=list, description="在团角色卡")
    muted: List[str] = Field(default_factory=list, description="静音角色名（不参与调度）")
    speaker_strategy: Literal["natural", "list", "pooled"] = Field(
        default="natural", description="发言调度策略"
    )
    variables: Dict[str, Any] = Field(default_factory=dict, description="游戏变量（数值/旗标/物品等）")
    round: int = 0
    wiki_maintain_interval: int = Field(default=5, description="每 N 回合自动维护 wiki")
    pending_wiki_notes: List[str] = Field(default_factory=list, description="暂存待维护进 wiki 的 DM 笔记")

    # 平台扩展字段
    ruleset: str = Field(default="freeform", description="规则集 ID：coc7 / dnd5e / cpred / freeform")
    module_id: str = Field(default="", description="来源模组 ID（可为空）")
    preset_wiki_id: str = Field(default="", description="导入的预埋基础世界观 Wiki ID（可为空）")
    summary: str = Field(default="", description="滚动剧情摘要")
    summary_upto: int = Field(default=0, description="已摘要到的消息下标（不含）")
    secrets: str = Field(default="", description="KP/DM 私密信息（严禁下发给玩家前端）")
    dm_outline: str = Field(default="", description="KP/DM 开团前隐式备团的故事大纲（严禁下发给玩家前端）")
    prepared_wiki_pages: List[str] = Field(
        default_factory=list, description="备团阶段选定重点查阅的基础 Wiki 页面标题"
    )
    prep_done: bool = Field(default=False, description="是否已完成开团前隐式备团")
    phase: SessionPhase = Field(
        default="idle", description="LangGraph 交互门禁阶段：idle / awaiting_roll / ended"
    )
    gate_mode: GateMode = Field(
        default="soft", description="门禁模式：soft（软门禁，默认推荐）或 strict（严格门禁）"
    )
    ended_reason: str = Field(default="", description="战役终局原因说明（仅 phase=='ended' 时非空）")
    last_graph_trace: List[str] = Field(
        default_factory=list, description="最近一次回合流经的 LangGraph 节点轨迹"
    )
    memory_entries: List[MemoryEntry] = Field(
        default_factory=list, description="结构化长期记忆条目库"
    )
    last_context_report: Dict[str, Any] = Field(
        default_factory=dict, description="最近一次上下文检查器报告（已脱敏）"
    )
    last_validation_report: Dict[str, Any] = Field(
        default_factory=dict, description="最近一次状态变更校验报告"
    )
    adversary_enabled: bool = Field(
        default=True, description="是否启用幕后反派 / 势力耦合时钟演化"
    )
    adversary_clocks: List[AdversaryClock] = Field(
        default_factory=list, description="幕后反派 / 势力时钟列表（下发前端必须经 to_public_dict 脱敏）"
    )
    last_adversary_ticks: List[Dict[str, Any]] = Field(
        default_factory=list, description="最近一轮触发的公开态势征兆列表（已脱敏）"
    )
    trajectory_enabled: bool = Field(
        default=True, description="是否启用低维可观测量延迟状态轨迹（Takens 轨迹）"
    )
    observable_trace: List[ObservableSnapshot] = Field(
        default_factory=list, description="最近回合的低维状态观测序列（仅含公开状态，无剧透）"
    )
    pacer_enabled: bool = Field(
        default=True, description="是否启用叙事压力 s 相变节拍器（测试特性，用户可随时关闭）"
    )
    pacer_state: PhasePacerState = Field(
        default_factory=PhasePacerState, description="相变节拍器公开状态（仅含归一化标量，无剧透）"
    )
    scene: SceneInfo = Field(default_factory=SceneInfo, description="当前场景信息")
    pending_checks: List[CheckRequest] = Field(default_factory=list, description="待玩家掷骰的检定请求")
    auto_roll: bool = Field(default=False, description="是否自动代掷玩家检定")
    suggested_actions: List[str] = Field(default_factory=list, description="当前行动建议")
    turn_snapshots: List[Dict[str, Any]] = Field(
        default_factory=list, description="最近 ≤10 条撤销快照（严禁下发给玩家前端）"
    )

    messages: List[ChatMessage] = Field(default_factory=list, exclude=True)
    wiki: Optional[WorldWiki] = Field(default=None, exclude=True)
