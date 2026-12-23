"""龙与地下城 5e（精简）规则集：d20 检定、优劣势、豁免、攻击与伤害骰。"""

import random
from typing import Dict, List, Optional

from ..dice import roll, roll_keep_highest, roll_keep_lowest
from ..models import CharacterSheet, CheckRequest, CheckResult, Resource, SheetChange
from .base import Ruleset, _ensure_condition, _find_key_case_insensitive, apply_generic_change

# 技能到主属性的映射（原创精简表）
_SKILL_ABILITY: Dict[str, str] = {
    "运动": "STR",
    "体操": "DEX",
    "巧手": "DEX",
    "隐匿": "DEX",
    "奥秘": "INT",
    "历史": "INT",
    "调查": "INT",
    "自然": "INT",
    "宗教": "INT",
    "察觉": "WIS",
    "洞察": "WIS",
    "医药": "WIS",
    "求生": "WIS",
    "驯兽": "WIS",
    "游说": "CHA",
    "欺瞒": "CHA",
    "威吓": "CHA",
    "表演": "CHA",
}

_ATTR_ALIAS: Dict[str, str] = {
    "力量": "STR",
    "敏捷": "DEX",
    "体质": "CON",
    "智力": "INT",
    "感知": "WIS",
    "魅力": "CHA",
}

_DND_SKILL_ALIASES: Dict[str, str] = {
    "侦查": "察觉",
    "感知": "察觉",
    "观察": "察觉",
    "聆听": "察觉",
    "潜行": "隐匿",
    "潜伏": "隐匿",
    "偷窃": "巧手",
    "开锁": "巧手",
    "撬锁": "巧手",
    "说服": "游说",
    "劝说": "游说",
    "交涉": "游说",
    "恐吓": "威吓",
    "威胁": "威吓",
    "医疗": "医药",
    "急救": "医药",
    "治疗": "医药",
    "神秘学": "奥秘",
    "魔法": "奥秘",
    "搜索": "调查",
    "搜查": "调查",
    "心理学": "洞察",
    "看破": "洞察",
    "欺骗": "欺瞒",
    "谎言": "欺瞒",
    "话术": "欺瞒",
    "生存": "求生",
    "追踪": "求生",
    "攀爬": "运动",
    "游泳": "运动",
    "平衡": "体操",
    "翻滚": "体操",
}


def ability_modifier(score: int) -> int:
    """D&D 5e 属性调整值：(score - 10) // 2。"""
    return (score - 10) // 2


class DnD5eRuleset(Ruleset):
    """D&D 5e 精简规则集（DM 主持）。"""

    id = "dnd5e"
    name = "龙与地下城 5e（精简）"
    gm_title = "DM"
    description = "d20 + 调整值 vs DC、优劣势、豁免与近战/法术攻击检定，适合奇幻地城冒险。"

    # -------------------- 角色表构建 --------------------
    def default_sheet(self, name: str) -> CharacterSheet:
        attrs = {"STR": 12, "DEX": 12, "CON": 12, "INT": 10, "WIS": 10, "CHA": 10}
        prof = 2
        hp = 10 + ability_modifier(attrs["CON"])
        skills = {
            k: ability_modifier(attrs[v]) + (prof if k in ("察觉", "运动", "调查") else 0)
            for k, v in _SKILL_ABILITY.items()
        }
        return CharacterSheet(
            name=name,
            ruleset=self.id,
            attributes=attrs,
            skills=skills,
            resources={"HP": Resource(current=hp, max=hp)},
            derived={
                "AC": 10 + ability_modifier(attrs["DEX"]),
                "先攻": ability_modifier(attrs["DEX"]),
                "熟练加值": prof,
            },
        )

    def random_sheet(self, name: str, rng: Optional[random.Random] = None) -> CharacterSheet:
        rng = rng or random.Random()
        attrs = {}
        for stat in ("STR", "DEX", "CON", "INT", "WIS", "CHA"):
            total, _, _ = roll_keep_highest(4, 6, keep=3, rng=rng)
            attrs[stat] = total
        prof = 2
        hp = max(6, 10 + ability_modifier(attrs["CON"]))
        # 随机挑选 4 项熟练技能
        skill_names = list(_SKILL_ABILITY.keys())
        rng.shuffle(skill_names)
        proficient = set(skill_names[:4])
        skills = {
            k: ability_modifier(attrs[v]) + (prof if k in proficient else 0)
            for k, v in _SKILL_ABILITY.items()
        }
        return CharacterSheet(
            name=name,
            ruleset=self.id,
            attributes=attrs,
            skills=skills,
            resources={"HP": Resource(current=hp, max=hp)},
            derived={
                "AC": 10 + ability_modifier(attrs["DEX"]),
                "先攻": ability_modifier(attrs["DEX"]),
                "熟练加值": prof,
            },
        )

    # -------------------- 检定结算 --------------------
    def _bonus_for(self, req: CheckRequest, sheet: Optional[CharacterSheet]) -> int:
        """计算本次检定的属性/技能加值。"""
        if sheet is None:
            return 0
        target = req.target.strip()
        if not target:
            return 0

        if req.kind == "skill":
            sk = _find_key_case_insensitive(sheet.skills, target)
            if sk is not None:
                return sheet.skills[sk]
            ability = _SKILL_ABILITY.get(target)
            if ability and ability in sheet.attributes:
                return ability_modifier(sheet.attributes[ability])

        if req.kind in ("attribute", "save"):
            alias = _ATTR_ALIAS.get(target, target.upper())
            ak = _find_key_case_insensitive(sheet.attributes, alias)
            if ak is not None:
                return ability_modifier(sheet.attributes[ak])

        if req.kind == "attack":
            prof = sheet.derived.get("熟练加值", 2)
            alias = _ATTR_ALIAS.get(target, target.upper())
            ak = _find_key_case_insensitive(sheet.attributes, alias)
            if ak is not None:
                return ability_modifier(sheet.attributes[ak]) + prof
            # 默认用 STR/DEX 中较高者作为攻击属性
            str_mod = ability_modifier(sheet.attributes.get("STR", 10))
            dex_mod = ability_modifier(sheet.attributes.get("DEX", 10))
            return max(str_mod, dex_mod) + prof

        return 0

    def resolve(
        self,
        req: CheckRequest,
        sheet: Optional[CharacterSheet],
        rng: Optional[random.Random] = None,
    ) -> CheckResult:
        rng = rng or random.Random()

        # 伤害掷骰
        if req.kind == "damage":
            expr = req.dice or "1d6"
            base, detail = roll(expr, rng=rng)
            total = max(0, base + req.modifier)
            mod_text = f"{req.modifier:+d}" if req.modifier else ""
            return CheckResult(
                request=req,
                rolls=[base],
                total=total,
                target_value=None,
                outcome="success",
                success=True,
                detail=f"{req.actor} 伤害掷骰：{detail}{mod_text}（总计 {total}）",
            )

        # 自定义骰
        if req.kind == "custom" and req.dice:
            base, detail = roll(req.dice, rng=rng)
            total = base + req.modifier
            ok = total >= req.dc if req.dc is not None else True
            return CheckResult(
                request=req,
                rolls=[base],
                total=total,
                target_value=req.dc,
                outcome="success" if ok else "failure",
                success=ok,
                detail=f"{req.actor} 掷骰：{detail}",
            )

        # d20（支持优劣势）
        if req.advantage in ("advantage", "bonus"):
            d20, all_rolls, _ = roll_keep_highest(2, 20, keep=1, rng=rng)
            roll_desc = f"2d20优势[{all_rolls[0]}/{all_rolls[1]}]取{d20}"
        elif req.advantage in ("disadvantage", "penalty"):
            d20, all_rolls, _ = roll_keep_lowest(2, 20, keep=1, rng=rng)
            roll_desc = f"2d20劣势[{all_rolls[0]}/{all_rolls[1]}]取{d20}"
        else:
            d20 = rng.randint(1, 20)
            all_rolls = [d20]
            roll_desc = f"1d20[{d20}]"

        bonus = self._bonus_for(req, sheet) + req.modifier
        total = d20 + bonus
        dc = req.dc if req.dc is not None else 12

        if d20 == 20:
            outcome, success, label = "critical", True, "自然20·大成功"
        elif d20 == 1:
            outcome, success, label = "fumble", False, "自然1·大失败"
        elif total >= dc:
            outcome, success, label = "success", True, "成功"
        else:
            outcome, success, label = "failure", False, "失败"

        target_name = req.target or req.kind
        detail = (
            f"{req.actor} {target_name}（DC {dc}）：{roll_desc}{bonus:+d}={total} → {label}"
        )
        return CheckResult(
            request=req,
            rolls=all_rolls,
            total=total,
            target_value=dc,
            outcome=outcome,
            success=success,
            detail=detail,
        )

    # -------------------- 数值变更 --------------------
    def apply_change(
        self,
        sheet: CharacterSheet,
        change: SheetChange,
        rng: Optional[random.Random] = None,
    ) -> str:
        desc, res_key, _ = apply_generic_change(sheet, change, rng=rng)
        if not desc:
            return ""
        notes = [desc]
        if res_key == "HP" and sheet.resources["HP"].current == 0:
            if _ensure_condition(sheet, "昏迷"):
                notes.append("HP 归零，附加状态「昏迷」")
        return "；".join(notes)

    def valid_attributes(self, sheet: Optional[CharacterSheet] = None) -> List[str]:
        base = ["STR", "DEX", "CON", "INT", "WIS", "CHA"]
        if sheet is not None:
            for k in sheet.attributes:
                if k not in base:
                    base.append(k)
        return base

    def valid_skills(self, sheet: Optional[CharacterSheet] = None) -> List[str]:
        merged = list(_SKILL_ABILITY.keys())
        if sheet is not None:
            for k in sheet.skills:
                if k not in merged:
                    merged.append(k)
        return merged

    def skill_aliases(self) -> Dict[str, str]:
        return dict(_DND_SKILL_ALIASES)

    def attribute_aliases(self) -> Dict[str, str]:
        return dict(_ATTR_ALIAS)

    # -------------------- Prompt 文本 --------------------
    def prompt_rules(self) -> str:
        skill_list = "、".join(_SKILL_ABILITY.keys())
        return (
            "规则集：龙与地下城 5e（精简）。"
            "核心判定为 d20 + 调整值（若熟练含熟练加值）vs DC；支持 advantage（优势）/disadvantage（劣势）。"
            "自然 20 为大成功，自然 1 为大失败。"
            "遇到有风险的行动、豁免或战斗攻击时，请在 check_requests 中发起检定并明确 dc；"
            "攻击用 kind='attack'（dc 为目标 AC），豁免用 kind='save'，伤害用 kind='damage' 与 dice 表达式。"
            f"\n标准技能清单：{skill_list}。"
            "\n硬性约束：发起技能检定时 target 必须从角色表已有技能或上述标准技能中选择，严禁凭空编造不存在的技能名。"
            "不要代替玩家掷骰。"
        )

    def sheet_summary(self, sheet: CharacterSheet) -> str:
        res_parts = [f"{k} {v.current}/{v.max}" for k, v in sheet.resources.items()]
        der_parts = [f"{k}:{v}" for k, v in sheet.derived.items()]
        attr_parts = [f"{k}:{v}({ability_modifier(v):+d})" for k, v in sheet.attributes.items()]
        lines = [f"{sheet.name}｜" + " ".join(res_parts + der_parts)]
        if attr_parts:
            lines.append("  属性：" + " ".join(attr_parts))
        if sheet.skills:
            skill_parts = [f"{k}:{v:+d}" for k, v in sorted(sheet.skills.items(), key=lambda kv: -kv[1])]
            lines.append("  技能：" + " ".join(skill_parts))
        if sheet.conditions:
            lines.append("  状态：" + "、".join(sheet.conditions))
        if sheet.inventory:
            lines.append("  装备/物品：" + "、".join(sheet.inventory[:10]))
        return "\n".join(lines)
