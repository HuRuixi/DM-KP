"""预埋基础世界观 Wiki 加载器：读取 data/preset_wikis/*.json 并支持导入/合并到会话。"""

import json
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from writing_assistant import WikiPage, WorldWiki

_DEFAULT_PRESET_WIKI_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "preset_wikis"

# 规则集 ID 到默认预埋 Wiki ID 的映射
_RULESET_DEFAULT_PRESET: Dict[str, str] = {
    "coc7": "coc7_mythos",
    "dnd5e": "dnd5e_fantasy",
    "cpred": "cpred_neon",
}


class PresetWikiDef(BaseModel):
    """预埋基础世界观 Wiki 定义。"""

    id: str = Field(..., description="预埋 Wiki 唯一 ID")
    title: str = Field(..., description="展示标题")
    ruleset: str = Field(default="freeform", description="适配规则集 ID")
    description: str = Field(default="", description="简介")
    pages: List[WikiPage] = Field(default_factory=list, description="预埋维基页面列表")


def _preset_dir(base_dir: Optional[Path] = None) -> Path:
    return Path(base_dir) if base_dir is not None else _DEFAULT_PRESET_WIKI_DIR


def preset_wiki_summary(preset: PresetWikiDef) -> Dict[str, Any]:
    """返回预埋 Wiki 摘要（供列表展示）。"""
    cats: List[str] = []
    for p in preset.pages:
        if p.category not in cats:
            cats.append(p.category)
    return {
        "id": preset.id,
        "title": preset.title,
        "ruleset": preset.ruleset,
        "description": preset.description,
        "page_count": len(preset.pages),
        "categories": cats,
    }


def list_preset_wikis(
    ruleset: Optional[str] = None,
    base_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """列出全部（或按规则集筛选的）预埋基础世界观 Wiki 摘要。"""
    directory = _preset_dir(base_dir)
    if not directory.is_dir():
        return []
    wanted = (ruleset or "").strip().lower()
    items: List[Dict[str, Any]] = []
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            preset = PresetWikiDef(**data)
            if wanted and preset.ruleset.lower() != wanted:
                continue
            items.append(preset_wiki_summary(preset))
        except Exception:
            continue
    return items


def load_preset_wiki(
    preset_id: str,
    base_dir: Optional[Path] = None,
) -> PresetWikiDef:
    """按 ID 加载预埋 Wiki 定义；不存在抛 FileNotFoundError。"""
    cleaned = (preset_id or "").strip()
    if not cleaned:
        raise FileNotFoundError("预埋 Wiki ID 不能为空")
    directory = _preset_dir(base_dir)
    direct = directory / f"{cleaned}.json"
    if direct.is_file():
        return PresetWikiDef(**json.loads(direct.read_text(encoding="utf-8")))
    if directory.is_dir():
        for path in sorted(directory.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("id") == cleaned:
                    return PresetWikiDef(**data)
            except Exception:
                continue
    raise FileNotFoundError(f"未找到预埋 Wiki：{cleaned}")


def default_preset_for_ruleset(ruleset: str) -> str:
    """返回规则集对应的默认预埋 Wiki ID（无则返回空字符串）。"""
    return _RULESET_DEFAULT_PRESET.get((ruleset or "").strip().lower(), "")


def build_world_wiki_from_preset(
    preset_id: str,
    base_dir: Optional[Path] = None,
) -> WorldWiki:
    """由预埋 Wiki 构建一份独立的 WorldWiki 副本。"""
    preset = load_preset_wiki(preset_id, base_dir=base_dir)
    wiki = WorldWiki(title=preset.title)
    for page in preset.pages:
        wiki.upsert_page(WikiPage(**page.model_dump()), touch=False)
    wiki.log_entry(f"导入预埋基础世界观：{preset.title}（{len(preset.pages)} 页）")
    return wiki


def merge_preset_into_wiki(
    existing: Optional[WorldWiki],
    preset_id: str,
    mode: Literal["merge", "replace"] = "merge",
    base_dir: Optional[Path] = None,
) -> Tuple[WorldWiki, int]:
    """将预埋 Wiki 导入或合并到已有 WorldWiki，返回 (新/更新后的 WorldWiki, 新增/覆盖页数)。

    - mode == "replace" 或 existing is None：返回全新预埋副本。
    - mode == "merge"：保留已有同名页与定制内容，仅补齐缺失的预埋页面。
    """
    preset = load_preset_wiki(preset_id, base_dir=base_dir)
    if existing is None or mode == "replace":
        wiki = build_world_wiki_from_preset(preset_id, base_dir=base_dir)
        return wiki, len(preset.pages)

    added = 0
    for page in preset.pages:
        pid = page.normalized_id()
        if existing.get_page(pid) is not None or existing.find_by_title(page.title) is not None:
            continue
        existing.upsert_page(WikiPage(**page.model_dump()), touch=False)
        added += 1
    if added > 0:
        existing.version += 1
        existing.log_entry(f"合并预埋世界观「{preset.title}」：新增 {added} 页")
    return existing, added
