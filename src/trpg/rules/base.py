"""可插拔规则集抽象基类与通用变更辅助函数。"""

import difflib
import random
from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Tuple

from ..dice import eval_value_expr
from ..models import CharacterSheet, CheckRequest, CheckResult, Resource, SheetChange, TrackedAsset


def _find_key_case_insensitive(mapping: dict, target: str) -> Optional[str]:
    """大小写不敏感查找字典键，返回实际键名。"""
    if target in mapping:
        return target
    lower = target.strip().lower()
    for key in mapping:
        if key.lower() == lower:
            return key
    return None


def _ensure_condition(sheet: CharacterSheet, cond: str) -> bool:
    """若状态尚不存在则追加，返回是否新增。"""
    if cond not in sheet.conditions:
        sheet.conditions.append(cond)
        return True
    return False


def apply_generic_change(
    sheet: CharacterSheet,
    change: SheetChange,
    rng: Optional[random.Random] = None,
    allow_new_skill: bool = False,
) -> tuple[str, Optional[str], int]:
    """将 SheetChange 应用到角色表的通用逻辑。

    返回 (变更描述, 命中的资源键或 None, 实际数值变化 delta)。
    allow_new_skill=False 时拒绝在封闭技能规则集下凭空新建技能键。
    """
    stat = change.stat.strip()
    val_str = str(change.value).strip()
    if not stat:
        return "", None, 0

    # 状态增减
    if stat.lower() in ("condition", "conditions", "状态"):
        if change.op == "set":
            if not val_str:
                sheet.conditions.clear()
                return "清空状态", None, 0
            items = [x.strip() for x in val_str.split(",") if x.strip()]
            sheet.conditions = items
            return f"状态设为 {'、'.join(items)}", None, 0
        # add：支持以 '-' 开头移除某状态
        if val_str.startswith("-") and len(val_str) > 1:
            rem = val_str[1:].strip()
            if rem in sheet.conditions:
                sheet.conditions.remove(rem)
                return f"移除状态「{rem}」", None, 0
            return f"无状态「{rem}」可移除", None, 0
        if val_str and val_str not in sheet.conditions:
            sheet.conditions.append(val_str)
            return f"获得状态「{val_str}」", None, 0
        return "", None, 0

    # 物品增减
    if stat.lower() in ("inventory", "item", "items", "物品", "道具"):
        if change.op == "set":
            items = [x.strip() for x in val_str.split(",") if x.strip()]
            sheet.inventory = items
            return f"物品栏设为 {'、'.join(items) or '空'}", None, 0
        if val_str.startswith("-") and len(val_str) > 1:
            rem = val_str[1:].strip()
            if rem in sheet.inventory:
                sheet.inventory.remove(rem)
                return f"失去物品「{rem}」", None, 0
            return f"物品栏中无「{rem}」", None, 0
        if val_str:
            sheet.inventory.append(val_str)
            return f"获得物品「{val_str}」", None, 0
        return "", None, 0

    # 数值求值
    try:
        num, detail = eval_value_expr(val_str, rng=rng)
    except ValueError:
        return f"忽略无法解析的变更 {stat}={val_str}", None, 0

    # 资源（HP / MP / SAN / LUCK 等）：clamp 在 [0, max]
    res_key = _find_key_case_insensitive(sheet.resources, stat)
    if res_key is not None:
        res: Resource = sheet.resources[res_key]
        old = res.current
        target = num if change.op == "set" else old + num
        res.current = max(0, min(res.max, target))
        actual_delta = res.current - old
        expr_hint = f"（{detail}）" if "d" in val_str.lower() else ""
        return f"{res_key} {old}→{res.current}/{res.max}{expr_hint}", res_key, actual_delta

    # 基础属性
    attr_key = _find_key_case_insensitive(sheet.attributes, stat)
    if attr_key is not None:
        old = sheet.attributes[attr_key]
        new_val = num if change.op == "set" else old + num
        sheet.attributes[attr_key] = max(0, new_val)
        return f"{attr_key} {old}→{sheet.attributes[attr_key]}", None, sheet.attributes[attr_key] - old

    # 衍生数值
    der_key = _find_key_case_insensitive(sheet.derived, stat)
    if der_key is not None:
        old = sheet.derived[der_key]
        new_val = num if change.op == "set" else old + num
        sheet.derived[der_key] = max(0, new_val)
        return f"{der_key} {old}→{sheet.derived[der_key]}", None, sheet.derived[der_key] - old

    # 技能（已存在，或开放技能系统下允许新建）
    skill_key = _find_key_case_insensitive(sheet.skills, stat)
    if skill_key is None and not allow_new_skill:
        return "", None, 0
    key = skill_key or stat
    old = sheet.skills.get(key, 0)
    new_val = num if change.op == "set" else old + num
    sheet.skills[key] = max(0, new_val)
    return f"{key} {old}→{sheet.skills[key]}", None, sheet.skills[key] - old


class Ruleset(ABC):
    """TRPG 可插拔规则集抽象基类。"""

    id: str = "base"
    name: str = "基础规则"
    gm_title: str = "主持人"
    description: str = ""

    @abstractmethod
    def default_sheet(self, name: str) -> CharacterSheet:
        """创建空白/标准默认角色表。"""

    @abstractmethod
    def random_sheet(self, name: str, rng: Optional[random.Random] = None) -> CharacterSheet:
        """随机生成一张可用角色表。"""

    @abstractmethod
    def resolve(
        self,
        req: CheckRequest,
        sheet: Optional[CharacterSheet],
        rng: Optional[random.Random] = None,
        assets: Optional[List[TrackedAsset]] = None,
        scene_location: str = "",
    ) -> CheckResult:
        """结算一次检定请求。"""

    @abstractmethod
    def apply_change(
        self,
        sheet: CharacterSheet,
        change: SheetChange,
        rng: Optional[random.Random] = None,
    ) -> str:
        """将数值/状态变更写回角色表，返回可读说明。"""

    @abstractmethod
    def prompt_rules(self) -> str:
        """返回注入 DM prompt 的简洁中文规则要点。"""

    @abstractmethod
    def sheet_summary(self, sheet: CharacterSheet) -> str:
        """返回注入 DM prompt 的简洁中文角色表摘要。"""

    # -------------------- 规范词表与防幻觉映射 --------------------
    def is_open_skill_system(self) -> bool:
        """是否为开放技能系统（仅自由跑团允许动态创建任意技能名）。"""
        return False

    def valid_attributes(self, sheet: Optional[CharacterSheet] = None) -> List[str]:
        """返回规则集或指定角色表允许的属性键列表。"""
        if sheet is None:
            return []
        return list(sheet.attributes.keys())

    def valid_skills(self, sheet: Optional[CharacterSheet] = None) -> List[str]:
        """返回规则集或指定角色表允许的技能键列表。"""
        if sheet is None:
            return []
        return list(sheet.skills.keys())

    def skill_aliases(self) -> Dict[str, str]:
        """返回常见同义词到规范技能名的映射字典。"""
        return {}

    def attribute_aliases(self) -> Dict[str, str]:
        """返回常见同义词到规范属性键的映射字典。"""
        return {}

    def resolve_weapon_skill(
        self,
        target: str,
        sheet: Optional[CharacterSheet] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """将武器/攻击目标解析为 (规范武器技能或属性名, 匹配类型 exact|alias|fuzzy|None)。"""
        return None, None

    def resolve_canonical_skill(
        self,
        target: str,
        sheet: Optional[CharacterSheet] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """将任意技能文本解析为 (规范技能名, 匹配类型 exact|alias|fuzzy|None)。"""
        cleaned = (target or "").strip()
        if not cleaned:
            return None, None
        valid = self.valid_skills(sheet)
        if not valid:
            return None, None
        valid_lower = {v.lower(): v for v in valid}

        # 1. 精确匹配（大小写不敏感）
        exact = valid_lower.get(cleaned.lower())
        if exact is not None:
            return exact, "exact"

        # 2. 同义词别名精确映射（忽略空白）
        compact = "".join(cleaned.split()).lower()
        aliases = self.skill_aliases()
        for alias_k, canonical in aliases.items():
            if alias_k.lower() == cleaned.lower() or "".join(alias_k.split()).lower() == compact:
                mapped = valid_lower.get(canonical.lower())
                if mapped is not None:
                    return mapped, "alias"

        # 3. 子串包含（规范技能名优先，其次别名字典键，长度 ≥ 2）
        cleaned_lower = cleaned.lower()
        for v in sorted(valid, key=len, reverse=True):
            if len(v) >= 2 and v.lower() in cleaned_lower:
                return v, "fuzzy"
        for alias_k in sorted(aliases.keys(), key=len, reverse=True):
            if len(alias_k) >= 2 and alias_k.lower() in cleaned_lower:
                mapped = valid_lower.get(aliases[alias_k].lower())
                if mapped is not None:
                    return mapped, "fuzzy"

        # 4. 编辑距离近似匹配（规范技能名优先，其次别名字典键）
        matches = difflib.get_close_matches(cleaned, valid, n=1, cutoff=0.6)
        if matches:
            return matches[0], "fuzzy"
        if aliases:
            alias_matches = difflib.get_close_matches(cleaned, list(aliases.keys()), n=1, cutoff=0.6)
            if alias_matches:
                mapped = valid_lower.get(aliases[alias_matches[0]].lower())
                if mapped is not None:
                    return mapped, "fuzzy"

        return None, None

    def resolve_canonical_attribute(
        self,
        target: str,
        sheet: Optional[CharacterSheet] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """将任意属性文本解析为 (规范属性键, 匹配类型 exact|alias|None)。"""
        cleaned = (target or "").strip()
        if not cleaned:
            return None, None
        valid = self.valid_attributes(sheet)
        if not valid:
            return None, None
        valid_lower = {v.lower(): v for v in valid}

        exact = valid_lower.get(cleaned.lower())
        if exact is not None:
            return exact, "exact"

        for alias_k, canonical in self.attribute_aliases().items():
            if alias_k.lower() == cleaned.lower():
                mapped = valid_lower.get(canonical.lower())
                if mapped is not None:
                    return mapped, "alias"

        return None, None
