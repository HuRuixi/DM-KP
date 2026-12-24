"""龙与地下城 5e（精简）规则集：d20 检定、优劣势、豁免、攻击与伤害骰。"""

import difflib
import random
from typing import Dict, List, Optional, Tuple

from ..assets import compute_equipment_modifiers, format_modifier_breakdown
from ..dice import roll, roll_keep_highest, roll_keep_lowest
from ..models import CharacterSheet, CheckRequest, CheckResult, Resource, SheetChange, TrackedAsset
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
    # 察觉
    "侦察": "察觉",
    "侦查": "察觉",
    "勘察": "察觉",
    "勘查": "察觉",
    "探查": "察觉",
    "警戒": "察觉",
    "盯梢": "察觉",
    "巡查": "察觉",
    "感知": "察觉",
    "观察": "察觉",
    "聆听": "察觉",
    "耳力": "察觉",
    "窃听": "察觉",
    "偷听": "察觉",
    "听觉": "察觉",
    # 隐匿
    "匿踪": "隐匿",
    "隐蔽": "隐匿",
    "猫步": "隐匿",
    "潜行": "隐匿",
    "潜伏": "隐匿",
    "跟踪": "隐匿",
    "尾随": "隐匿",
    # 巧手
    "偷窃": "巧手",
    "开锁": "巧手",
    "撬锁": "巧手",
    "拆弹": "巧手",
    # 游说 / 欺瞒 / 威吓
    "说服": "游说",
    "劝说": "游说",
    "交涉": "游说",
    "谈判": "游说",
    "恐吓": "威吓",
    "威胁": "威吓",
    "胁迫": "威吓",
    "欺骗": "欺瞒",
    "谎言": "欺瞒",
    "话术": "欺瞒",
    "套话": "欺瞒",
    "忽悠": "欺瞒",
    "诈唬": "欺瞒",
    # 医药
    "医疗": "医药",
    "急救": "医药",
    "治疗": "医药",
    "包扎": "医药",
    "止血": "医药",
    "外科": "医药",
    "验尸": "医药",
    "医术": "医药",
    # 调查 / 奥秘 / 洞察
    "神秘学": "奥秘",
    "魔法": "奥秘",
    "搜索": "调查",
    "搜查": "调查",
    "搜证": "调查",
    "分析": "调查",
    "推理": "调查",
    "心理学": "洞察",
    "看破": "洞察",
    "察言观色": "洞察",
    "读心": "洞察",
    # 求生 / 运动 / 体操
    "生存": "求生",
    "追踪": "求生",
    "攀爬": "运动",
    "游泳": "运动",
    "平衡": "体操",
    "翻滚": "体操",
    "躲闪": "体操",
    "闪避": "体操",
    "闪躲": "体操",
    "招架": "体操",
    "规避": "体操",
}

# 武器/攻击目标 -> D&D 5e 攻击主属性（DEX 或 STR）
_DND_WEAPON_ALIASES: Dict[str, str] = {
    # 远程 / 灵巧 -> DEX
    "弓": "DEX",
    "长弓": "DEX",
    "短弓": "DEX",
    "弩": "DEX",
    "轻弩": "DEX",
    "重弩": "DEX",
    "手弩": "DEX",
    "匕首": "DEX",
    "细剑": "DEX",
    "短剑": "DEX",
    "刺剑": "DEX",
    "弯刀": "DEX",
    "飞刀": "DEX",
    "飞镖": "DEX",
    "吹箭": "DEX",
    "步枪": "DEX",
    "突击步枪": "DEX",
    "狙击枪": "DEX",
    "长步枪": "DEX",
    "手枪": "DEX",
    "左轮": "DEX",
    "霰弹枪": "DEX",
    "冲锋枪": "DEX",
    "射击": "DEX",
    "开枪": "DEX",
    "点射": "DEX",
    # 重型 / 近战 -> STR
    "长剑": "STR",
    "巨剑": "STR",
    "阔剑": "STR",
    "大刀": "STR",
    "战斧": "STR",
    "巨斧": "STR",
    "手斧": "STR",
    "战锤": "STR",
    "巨锤": "STR",
    "长矛": "STR",
    "战戟": "STR",
    "戟": "STR",
    "撬棍": "STR",
    "棍棒": "STR",
    "球棒": "STR",
    "铁棍": "STR",
    "拳头": "STR",
    "徒手": "STR",
    "斗殴": "STR",
    "肉搏": "STR",
    "格斗": "STR",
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

    def resolve_weapon_skill(
        self,
        target: str,
        sheet: Optional[CharacterSheet] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """将武器/攻击目标解析为 D&D5e 攻击主属性（DEX 或 STR）。"""
        cleaned = (target or "").strip()
        if not cleaned:
            return None, None
        upper = cleaned.upper()
        if upper in ("STR", "DEX"):
            return upper, "exact"
        if cleaned in _ATTR_ALIAS and _ATTR_ALIAS[cleaned] in ("STR", "DEX"):
            return _ATTR_ALIAS[cleaned], "alias"
        cleaned_l = cleaned.lower()
        for alias_k, attr_key in _DND_WEAPON_ALIASES.items():
            if alias_k.lower() == cleaned_l:
                return attr_key, "alias"
        for alias_k in sorted(_DND_WEAPON_ALIASES.keys(), key=len, reverse=True):
            if len(alias_k) >= 2 and alias_k.lower() in cleaned_l:
                return _DND_WEAPON_ALIASES[alias_k], "fuzzy"
        matches = difflib.get_close_matches(cleaned, list(_DND_WEAPON_ALIASES.keys()), n=1, cutoff=0.6)
        if matches:
            return _DND_WEAPON_ALIASES[matches[0]], "fuzzy"
        return None, None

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
            canon_sk, _ = self.resolve_canonical_skill(target, sheet)
            if canon_sk is not None:
                sk2 = _find_key_case_insensitive(sheet.skills, canon_sk)
                if sk2 is not None:
                    return sheet.skills[sk2]
                ability = _SKILL_ABILITY.get(canon_sk)
                if ability and ability in sheet.attributes:
                    return ability_modifier(sheet.attributes[ability])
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
            weapon_attr, _ = self.resolve_weapon_skill(target, sheet)
            if weapon_attr and weapon_attr in sheet.attributes:
                return ability_modifier(sheet.attributes[weapon_attr]) + prof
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
        assets: Optional[List[TrackedAsset]] = None,
        scene_location: str = "",
    ) -> CheckResult:
        rng = rng or random.Random()

        resolved_target = ""
        if req.kind == "attack" and req.target:
            resolved_target = self.resolve_weapon_skill(req.target, sheet)[0] or ""
        elif req.kind == "skill" and req.target:
            resolved_target = self.resolve_canonical_skill(req.target, sheet)[0] or ""

        # 伤害掷骰
        if req.kind == "damage":
            expr = req.dice or "1d6"
            base, detail = roll(expr, rng=rng)
            equip_bonus, breakdown = compute_equipment_modifiers(
                req, sheet, assets=assets, scene_location=scene_location, resolved_target=resolved_target
            )
            total = max(0, base + req.modifier + equip_bonus)
            mod_text = f"{req.modifier:+d}" if req.modifier else ""
            equip_note = format_modifier_breakdown(breakdown)
            return CheckResult(
                request=req,
                rolls=[base],
                total=total,
                target_value=None,
                outcome="success",
                success=True,
                detail=f"{req.actor} 伤害掷骰：{detail}{mod_text}（总计 {total}）{equip_note}",
                modifier_breakdown=breakdown,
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

        equip_bonus, breakdown = compute_equipment_modifiers(
            req, sheet, assets=assets, scene_location=scene_location, resolved_target=resolved_target
        )
        bonus = self._bonus_for(req, sheet) + req.modifier + equip_bonus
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
        equip_note = format_modifier_breakdown(breakdown)
        detail = (
            f"{req.actor} {target_name}（DC {dc}）：{roll_desc}{bonus:+d}={total} → {label}{equip_note}"
        )
        return CheckResult(
            request=req,
            rolls=all_rolls,
            total=total,
            target_value=dc,
            outcome=outcome,
            success=success,
            detail=detail,
            modifier_breakdown=breakdown,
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
