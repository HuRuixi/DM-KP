"""TRPG 数据模型：角色卡、人设、会话消息与 DM 补丁。

角色卡借鉴 SillyTavern v2 精简版：分层字段 + 角色级提示词覆盖 +
talkativeness 发言权重 + depth_prompt 角色注。
"""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from writing_assistant import WorldWiki


class CharacterCard(BaseModel):
    """角色卡：制造一个角色 Agent 所需的全部人设素材。"""

    name: str = Field(..., description="角色名")
    description: str = Field(default="", description="角色核心定义（外貌/背景/设定）")
    personality: str = Field(default="", description="性格一句话摘要")
    first_mes: str = Field(default="", description="开场白（作为会话中该角色首条消息）")
    mes_example: str = Field(default="", description="示例对话（<START> 分隔，{{char}}/{{user}} 宏）")
    system_prompt: str = Field(default="", description="角色级主提示词（留空用默认扮演指令）")
    post_history_instructions: str = Field(default="", description="史后指令（压在对话历史后的最终指令）")
    talkativeness: float = Field(default=0.5, ge=0.0, le=1.0, description="发言积极性（natural 调度掷骰阈值）")
    depth_prompt: str = Field(default="", description="角色注：注入到对话历史末尾前的提醒")
    tags: List[str] = Field(default_factory=list, description="标签（管理用）")


class Persona(BaseModel):
    """玩家人设（扮演模式）。"""

    name: str = Field(default="玩家", description="玩家角色名")
    description: str = Field(default="", description="玩家角色设定")


class ChatMessage(BaseModel):
    """会话消息。kind 决定 prompt 中的角色映射与界面展示样式。"""

    name: str = Field(..., description="说话者名称（DM/角色名/玩家名/系统）")
    kind: Literal["dm", "user", "character", "system"] = Field(..., description="消息类型")
    content: str = Field(default="")
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())


class StatePatch(BaseModel):
    """DM 输出的单个确定性状态补丁。"""

    target: str = Field(..., description="目标：角色名 / party / world 等")
    field: str = Field(..., description="字段：status/location/inventory/relationship/variable 等")
    value: str = Field(..., description="新值")


class SessionPatch(BaseModel):
    """DM 的结构化输出：旁白 + 状态补丁 + wiki 记录。"""

    narration: str = Field(default="", description="本轮旁白叙述（不超过 400 字）")
    state_changes: List[StatePatch] = Field(default_factory=list, description="确定性状态补丁（仅声明实际变化）")
    wiki_notes: str = Field(default="", description="需记入世界wiki的新设定/关键事件（无则留空）")


class SessionState(BaseModel):
    """TRPG 会话状态。

    messages 与 wiki 不参与 session.json 序列化——分别持久化为
    messages.jsonl 与 wiki/ 目录（由 TRPGStore 处理）。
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

    messages: List[ChatMessage] = Field(default_factory=list, exclude=True)
    wiki: Optional[WorldWiki] = Field(default=None, exclude=True)
