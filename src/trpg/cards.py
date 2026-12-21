"""角色卡库：跨会话复用的角色卡持久化（data/trpg/cards/<名>.json）。

兼容 SillyTavern 角色卡 JSON 导入：V1 平铺 / V2(data.*) / V3(宽松) / Pygmalion 别名。
"""

import json
import re
from pathlib import Path
from typing import List, Optional

from .models import CharacterCard


class CardStore:
    """角色卡文件库。"""

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, name: str) -> Path:
        safe = re.sub(r'[<>:"/\\|?*]', "_", name.strip()) or "unnamed"
        return self.root / f"{safe}.json"

    def list_cards(self) -> List[str]:
        """返回库中全部角色卡名。"""
        return sorted(p.stem for p in self.root.glob("*.json"))

    def load(self, name: str) -> Optional[CharacterCard]:
        """按名加载角色卡，不存在或损坏返回 None。"""
        path = self._path(name)
        if not path.exists():
            return None
        try:
            return CharacterCard(**json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            return None

    def save(self, card: CharacterCard) -> None:
        """保存角色卡（同名覆盖）。"""
        self._path(card.name).write_text(
            card.model_dump_json(indent=2), encoding="utf-8"
        )

    def delete(self, name: str) -> bool:
        """删除角色卡，返回是否删除成功。"""
        path = self._path(name)
        if path.exists():
            path.unlink()
            return True
        return False


# ------------------------------------------------------------------ #
#  SillyTavern 兼容导入
# ------------------------------------------------------------------ #

def _clamp_talkativeness(value) -> float:
    """talkativeness 规整到 [0, 1]，异常值回退 0.5。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 0.5
    return max(0.0, min(1.0, v))


def _map_st_fields(d: dict) -> CharacterCard:
    """把归一化后的 ST 字段字典映射为 CharacterCard。"""
    name = str(d.get("name", "")).strip()
    if not name:
        raise ValueError("角色卡缺少角色名（name）")
    extensions = d.get("extensions") or {}
    depth_prompt = ""
    if isinstance(extensions.get("depth_prompt"), dict):
        depth_prompt = str(extensions["depth_prompt"].get("prompt", ""))
    tags = d.get("tags", [])
    if not isinstance(tags, list):
        tags = [str(tags)] if tags else []
    # scenario 属会话级，按约定丢弃；alternate_greetings 本系统无对应字段，忽略
    return CharacterCard(
        name=name,
        description=str(d.get("description", "")),
        personality=str(d.get("personality", "")),
        first_mes=str(d.get("first_mes", "")),
        mes_example=str(d.get("mes_example", "")),
        system_prompt=str(d.get("system_prompt", "")),
        post_history_instructions=str(d.get("post_history_instructions", "")),
        talkativeness=_clamp_talkativeness(
            extensions.get("talkativeness", d.get("talkativeness", 0.5))
        ),
        depth_prompt=depth_prompt,
        tags=[str(t) for t in tags],
    )


def parse_card_json(text: str) -> CharacterCard:
    """解析 SillyTavern 兼容角色卡 JSON（V1 平铺 / V2(data.*) / V3(宽松) / Pygmalion 别名）。

    非法 JSON、结构不可识别、缺角色名时抛 ValueError（信息可读）。
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"不是合法的 JSON 文件：{e}")
    if not isinstance(data, dict):
        raise ValueError("角色卡 JSON 顶层必须是对象")

    # V2 / V3：核心字段在 data 对象内
    if isinstance(data.get("data"), dict) and (
        "description" in data["data"] or data.get("spec", "").startswith("chara_card")
    ):
        return _map_st_fields(data["data"])

    # Pygmalion / gradio 别名格式
    if any(k in data for k in ("char_persona", "char_greeting", "example_dialogue", "world_scenario")):
        return _map_st_fields({
            "name": data.get("char_name", data.get("name", "")),
            "description": data.get("char_persona", ""),
            "personality": data.get("personality", ""),
            "first_mes": data.get("char_greeting", ""),
            "mes_example": data.get("example_dialogue", ""),
            "talkativeness": data.get("talkativeness", 0.5),
            "tags": data.get("tags", []),
        })

    # V1 平铺（含 ST 旧扩展顶层 talkativeness）
    if "description" in data or "first_mes" in data:
        return _map_st_fields(data)

    raise ValueError("无法识别的角色卡格式（支持 ST V1 平铺 / V2 / V3 / Pygmalion JSON）")


def import_card(text: str) -> CharacterCard:
    """导入入口：解析 + 规整，返回可入库的 CharacterCard。"""
    return parse_card_json(text)

