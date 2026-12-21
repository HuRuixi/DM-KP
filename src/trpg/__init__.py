"""TRPG Agent 包：与写作助理并行的桌面角色扮演多智能体系统。

复用 writing_assistant 的 LLM 客户端、世界wiki 与持久化模式，
由 DMAgent 主持旁白，CharacterAgent 群扮演，TRPGSession 编排回合。
"""

from .models import (
    CharacterCard,
    ChatMessage,
    Persona,
    SessionPatch,
    SessionState,
    StatePatch,
)
from .dice import roll
from .cards import CardStore, import_card, parse_card_json
from .card_smith import forge_card
from .dm_agent import DMAgent
from .character_agent import CharacterAgent
from .session import TRPGSession, build_wiki_seed_text
from .store import TRPGStore

__all__ = [
    "CharacterCard",
    "ChatMessage",
    "Persona",
    "SessionPatch",
    "SessionState",
    "StatePatch",
    "roll",
    "CardStore",
    "import_card",
    "parse_card_json",
    "forge_card",
    "DMAgent",
    "CharacterAgent",
    "TRPGSession",
    "TRPGStore",
    "build_wiki_seed_text",
]
