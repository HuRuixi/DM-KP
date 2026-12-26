"""原创短篇模组加载器（data/modules/*.json，纳入 git 版本管理）。"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from .models import CharacterCard, Persona

DEFAULT_MODULES_DIR = Path(__file__).resolve().parents[2] / "data" / "modules"


class ModuleDef(BaseModel):
    """一个可开团的原创短篇模组定义。"""

    id: str = Field(..., description="模组唯一 ID")
    title: str = Field(..., description="模组标题")
    ruleset: str = Field(default="freeform", description="适配规则集 ID")
    tagline: str = Field(default="", description="一句话简介（玩家可见）")
    scenario: str = Field(default="", description="战役背景（玩家可见）")
    secrets: str = Field(default="", description="KP/DM 私密信息（严禁向玩家展示）")
    launch: Dict[str, Any] = Field(default_factory=dict, exclude=True)
    opening_hook: str = Field(default="", description="开场引子")
    persona: Persona = Field(default_factory=Persona, description="预生成玩家角色（可含角色表）")
    companions: List[CharacterCard] = Field(default_factory=list, description="推荐 AI 同伴角色卡")


def module_summary(mod: ModuleDef) -> Dict[str, Any]:
    """导出模组摘要（严格不含 secrets）。"""
    return {
        "id": mod.id,
        "title": mod.title,
        "ruleset": mod.ruleset,
        "tagline": mod.tagline,
        "opening_hook": mod.opening_hook,
        "companion_count": len(mod.companions),
    }


def list_modules(modules_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """列出全部可用模组摘要（按 ID 排序，不含 secrets）。"""
    root = Path(modules_dir) if modules_dir else DEFAULT_MODULES_DIR
    if not root.is_dir():
        return []
    items: List[Dict[str, Any]] = []
    for path in sorted(root.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            mod = ModuleDef(**data)
            items.append(module_summary(mod))
        except Exception:
            continue
    return items


def load_module(module_id: str, modules_dir: Optional[Path] = None) -> Optional[ModuleDef]:
    """按 ID 加载模组详情；不存在或损坏返回 None。"""
    root = Path(modules_dir) if modules_dir else DEFAULT_MODULES_DIR
    if not root.is_dir():
        return None
    target_id = (module_id or "").strip()
    if not target_id:
        return None
    direct = root / f"{target_id}.json"
    if direct.exists():
        try:
            return ModuleDef(**json.loads(direct.read_text(encoding="utf-8")))
        except Exception:
            return None
    for path in root.glob("*.json"):
        try:
            mod = ModuleDef(**json.loads(path.read_text(encoding="utf-8")))
            if mod.id == target_id:
                return mod
        except Exception:
            continue
    return None
