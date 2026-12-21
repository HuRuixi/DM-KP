"""TRPG Agent 包：与写作助理并行的桌面角色扮演多智能体系统。

复用 writing_assistant 的 LLM 客户端、世界wiki 与持久化模式，
由 DMAgent 主持旁白，CharacterAgent 群扮演，TRPGSession 编排回合，
并通过可插拔规则集（CoC 7e / D&D 5e-lite / Freeform）结算检定与角色表变更。
"""

from .models import (
    CampaignPrep,
    CharacterCard,
    CharacterSheet,
    ChatMessage,
    CheckRequest,
    CheckResult,
    Persona,
    Resource,
    SceneInfo,
    SessionPatch,
    SessionState,
    SheetChange,
    StatePatch,
)
from .dice import (
    eval_value_expr,
    max_value_expr,
    roll,
    roll_d100_bonus_penalty,
    roll_keep_highest,
    roll_keep_lowest,
)
from .rules import (
    RULESETS,
    Ruleset,
    get_ruleset,
    list_rulesets,
)
from .fake_llm import FakeLLMClient
from .cards import CardStore, import_card, parse_card_json
from .card_smith import forge_card
from .dm_agent import DMAgent, StreamMarkerFilter, split_dm_output
from .character_agent import CharacterAgent
from .modules import ModuleDef, list_modules, load_module, module_summary
from .preset_wikis import (
    PresetWikiDef,
    build_world_wiki_from_preset,
    default_preset_for_ruleset,
    list_preset_wikis,
    load_preset_wiki,
    merge_preset_into_wiki,
    preset_wiki_summary,
)
from .session import TRPGSession, build_wiki_seed_text
from .store import TRPGStore

__all__ = [
    "CampaignPrep",
    "CharacterCard",
    "CharacterSheet",
    "ChatMessage",
    "CheckRequest",
    "CheckResult",
    "Persona",
    "Resource",
    "SceneInfo",
    "SessionPatch",
    "SessionState",
    "SheetChange",
    "StatePatch",
    "roll",
    "roll_keep_highest",
    "roll_keep_lowest",
    "roll_d100_bonus_penalty",
    "eval_value_expr",
    "max_value_expr",
    "RULESETS",
    "Ruleset",
    "get_ruleset",
    "list_rulesets",
    "FakeLLMClient",
    "CardStore",
    "import_card",
    "parse_card_json",
    "forge_card",
    "DMAgent",
    "StreamMarkerFilter",
    "split_dm_output",
    "CharacterAgent",
    "ModuleDef",
    "list_modules",
    "load_module",
    "module_summary",
    "PresetWikiDef",
    "list_preset_wikis",
    "load_preset_wiki",
    "preset_wiki_summary",
    "default_preset_for_ruleset",
    "build_world_wiki_from_preset",
    "merge_preset_into_wiki",
    "TRPGSession",
    "TRPGStore",
    "build_wiki_seed_text",
]
