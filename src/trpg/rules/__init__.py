"""可插拔规则集注册表。"""

from typing import Dict, List

from .base import Ruleset
from .coc7 import CoC7Ruleset
from .cpred import CyberpunkRed2049Ruleset, CyberpunkRedRuleset
from .dnd5e import DnD5eRuleset
from .freeform import FreeformRuleset

RULESETS: Dict[str, Ruleset] = {
    "coc7": CoC7Ruleset(),
    "dnd5e": DnD5eRuleset(),
    "cpred": CyberpunkRedRuleset(),
    "cpred2049": CyberpunkRed2049Ruleset(),
    "freeform": FreeformRuleset(),
}


def get_ruleset(ruleset_id: str) -> Ruleset:
    """按 ID 获取规则集实例；未知或为空时回退至 freeform。"""
    key = (ruleset_id or "freeform").strip().lower()
    return RULESETS.get(key, RULESETS["freeform"])


def list_rulesets() -> List[Dict[str, str]]:
    """返回所有内置规则集的元数据列表。"""
    return [
        {
            "id": r.id,
            "name": r.name,
            "gm_title": r.gm_title,
            "description": r.description,
        }
        for r in RULESETS.values()
    ]


__all__ = [
    "Ruleset",
    "CoC7Ruleset",
    "DnD5eRuleset",
    "CyberpunkRedRuleset",
    "CyberpunkRed2049Ruleset",
    "FreeformRuleset",
    "RULESETS",
    "get_ruleset",
    "list_rulesets",
]
