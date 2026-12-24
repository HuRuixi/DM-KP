"""克苏鲁的呼唤 7e（精简）规则集：百分骰技能、奖惩骰、理智检定与疯狂提示。"""

import difflib
import random
from typing import Dict, List, Optional, Tuple

from ..assets import compute_equipment_modifiers, format_modifier_breakdown
from ..dice import eval_value_expr, max_value_expr, roll, roll_d100_bonus_penalty
from ..models import CharacterSheet, CheckRequest, CheckResult, Resource, SheetChange, TrackedAsset
from .base import Ruleset, _ensure_condition, _find_key_case_insensitive, apply_generic_change

# 常用中文技能及基础值（原创精简表）
_COC_BASE_SKILLS: Dict[str, int] = {
    "侦查": 25,
    "聆听": 20,
    "图书馆使用": 20,
    "心理学": 10,
    "闪避": 25,
    "斗殴": 25,
    "潜行": 20,
    "说服": 10,
    "话术": 5,
    "急救": 30,
    "锁匠": 1,
    "医学": 1,
    "神秘学": 5,
    "克苏鲁神话": 0,
    "射击": 20,
    "驾驶": 20,
    "信用评级": 15,
    "历史": 5,
    "博物学": 10,
    "精神分析": 1,
}

# 属性中文别名
_ATTR_ALIAS: Dict[str, str] = {
    "力量": "STR",
    "体质": "CON",
    "体型": "SIZ",
    "敏捷": "DEX",
    "外貌": "APP",
    "智力": "INT",
    "灵感": "INT",
    "意志": "POW",
    "教育": "EDU",
    "幸运": "LUCK",
    "理智": "SAN",
}

# 常用技能同义词映射（防幻觉自动纠偏）
_COC_SKILL_ALIASES: Dict[str, str] = {
    # 侦查
    "侦察": "侦查",
    "勘察": "侦查",
    "勘查": "侦查",
    "探查": "侦查",
    "警戒": "侦查",
    "盯梢": "侦查",
    "巡查": "侦查",
    "观察": "侦查",
    "调查": "侦查",
    "搜索": "侦查",
    "察觉": "侦查",
    "搜查": "侦查",
    "搜寻": "侦查",
    "环顾": "侦查",
    "扫视": "侦查",
    # 聆听
    "耳力": "聆听",
    "窃听": "聆听",
    "听觉": "聆听",
    "倾听": "聆听",
    "偷听": "聆听",
    # 锁匠
    "开锁": "锁匠",
    "撬锁": "锁匠",
    "开锁术": "锁匠",
    # 医学 / 急救
    "医术": "医学",
    "外科": "医学",
    "验尸": "医学",
    "法医": "医学",
    "治疗": "急救",
    "包扎": "急救",
    "止血": "急救",
    "抢救": "急救",
    "医疗": "急救",
    # 斗殴
    "格斗": "斗殴",
    "肉搏": "斗殴",
    "徒手": "斗殴",
    "拳头": "斗殴",
    "拳击": "斗殴",
    "近战": "斗殴",
    "匕首": "斗殴",
    "短刀": "斗殴",
    "棍棒": "斗殴",
    "冷兵器": "斗殴",
    # 说服 / 话术
    "交涉": "说服",
    "游说": "说服",
    "劝说": "说服",
    "谈判": "说服",
    "胁迫": "说服",
    "威胁": "说服",
    "威吓": "说服",
    "恐吓": "说服",
    "骗术": "话术",
    "欺骗": "话术",
    "欺瞒": "话术",
    "套话": "话术",
    "忽悠": "话术",
    "诈唬": "话术",
    # 潜行 / 闪避
    "匿踪": "潜行",
    "隐蔽": "潜行",
    "猫步": "潜行",
    "隐匿": "潜行",
    "潜伏": "潜行",
    "跟踪": "潜行",
    "尾随": "潜行",
    "躲闪": "闪避",
    "躲避": "闪避",
    "招架": "闪避",
    "翻滚": "闪避",
    "规避": "闪避",
    "闪躲": "闪避",
    # 射击
    "枪械": "射击",
    "手枪": "射击",
    "步枪": "射击",
    "长步枪": "射击",
    "突击步枪": "射击",
    "狙击": "射击",
    "狙击枪": "射击",
    "霰弹枪": "射击",
    "散弹枪": "射击",
    "左轮": "射击",
    "冲锋枪": "射击",
    "开枪": "射击",
    "点射": "射击",
    "弓": "射击",
    "弩": "射击",
    # 其余常用技能
    "图书馆": "图书馆使用",
    "查资料": "图书馆使用",
    "检索": "图书馆使用",
    "心理": "心理学",
    "洞察": "心理学",
    "读心": "心理学",
    "察言观色": "心理学",
    "开车": "驾驶",
    "飙车": "驾驶",
    "神秘": "神秘学",
    "神话": "克苏鲁神话",
    "历史学": "历史",
    "自然": "博物学",
}

# 武器/攻击目标 -> 规范战斗技能
_COC_WEAPON_ALIASES: Dict[str, str] = {
    "匕首": "斗殴",
    "短刀": "斗殴",
    "小刀": "斗殴",
    "武士刀": "斗殴",
    "长刀": "斗殴",
    "斧": "斗殴",
    "撬棍": "斗殴",
    "棍棒": "斗殴",
    "球棒": "斗殴",
    "铁棍": "斗殴",
    "拳头": "斗殴",
    "徒手": "斗殴",
    "斗殴": "斗殴",
    "格斗": "斗殴",
    "肉搏": "斗殴",
    "拳击": "斗殴",
    "踢": "斗殴",
    "近战": "斗殴",
    "冷兵器": "斗殴",
    "步枪": "射击",
    "突击步枪": "射击",
    "狙击枪": "射击",
    "狙击步枪": "射击",
    "长步枪": "射击",
    "卡宾枪": "射击",
    "猎枪": "射击",
    "手枪": "射击",
    "重型手枪": "射击",
    "左轮": "射击",
    "霰弹枪": "射击",
    "散弹枪": "射击",
    "冲锋枪": "射击",
    "机枪": "射击",
    "弓": "射击",
    "弩": "射击",
    "射击": "射击",
    "枪械": "射击",
    "开枪": "射击",
    "点射": "射击",
}

_DIFFICULTY_LABEL = {
    "regular": "常规",
    "hard": "困难",
    "extreme": "极难",
}


class CoC7Ruleset(Ruleset):
    """CoC 7e 精简规则集（KP 主持）。"""

    id = "coc7"
    name = "克苏鲁的呼唤 7e（精简）"
    gm_title = "KP"
    description = "d100 技能检定、常规/困难/极难等级、奖惩骰与理智值（SAN）系统，适合调查与恐怖题材。"

    # -------------------- 角色表构建 --------------------
    def default_sheet(self, name: str) -> CharacterSheet:
        attrs = {"STR": 50, "CON": 50, "SIZ": 55, "DEX": 50, "APP": 50, "INT": 60, "POW": 50, "EDU": 60}
        hp = (attrs["CON"] + attrs["SIZ"]) // 10
        mp = attrs["POW"] // 5
        skills = dict(_COC_BASE_SKILLS)
        skills["闪避"] = attrs["DEX"] // 2
        return CharacterSheet(
            name=name,
            ruleset=self.id,
            attributes=attrs,
            skills=skills,
            resources={
                "HP": Resource(current=hp, max=hp),
                "MP": Resource(current=mp, max=mp),
                "SAN": Resource(current=attrs["POW"], max=99),
                "LUCK": Resource(current=50, max=99),
            },
            derived={"MOV": 8, "体格": 0},
        )

    def random_sheet(self, name: str, rng: Optional[random.Random] = None) -> CharacterSheet:
        rng = rng or random.Random()
        attrs = {
            "STR": roll("3d6", rng)[0] * 5,
            "CON": roll("3d6", rng)[0] * 5,
            "DEX": roll("3d6", rng)[0] * 5,
            "APP": roll("3d6", rng)[0] * 5,
            "POW": roll("3d6", rng)[0] * 5,
            "SIZ": (roll("2d6", rng)[0] + 6) * 5,
            "INT": (roll("2d6", rng)[0] + 6) * 5,
            "EDU": (roll("2d6", rng)[0] + 6) * 5,
        }
        luck = roll("3d6", rng)[0] * 5
        hp = max(1, (attrs["CON"] + attrs["SIZ"]) // 10)
        mp = max(1, attrs["POW"] // 5)
        san = min(99, attrs["POW"])

        # 随机分配一些调查员技能加值，使角色立即可玩
        skills = dict(_COC_BASE_SKILLS)
        skills["闪避"] = attrs["DEX"] // 2
        boost_pool = ["侦查", "聆听", "图书馆使用", "心理学", "说服", "急救", "潜行", "神秘学", "历史", "射击"]
        rng.shuffle(boost_pool)
        for skill_name, bonus in zip(boost_pool[:5], (35, 30, 25, 20, 15)):
            skills[skill_name] = min(85, skills.get(skill_name, 0) + bonus)

        mov = 8
        if attrs["STR"] < attrs["SIZ"] and attrs["DEX"] < attrs["SIZ"]:
            mov = 7
        elif attrs["STR"] > attrs["SIZ"] and attrs["DEX"] > attrs["SIZ"]:
            mov = 9
        total_st = attrs["STR"] + attrs["SIZ"]
        build = -2 if total_st <= 64 else -1 if total_st <= 84 else 0 if total_st <= 124 else 1

        return CharacterSheet(
            name=name,
            ruleset=self.id,
            attributes=attrs,
            skills=skills,
            resources={
                "HP": Resource(current=hp, max=hp),
                "MP": Resource(current=mp, max=mp),
                "SAN": Resource(current=san, max=99),
                "LUCK": Resource(current=luck, max=99),
            },
            derived={"MOV": mov, "体格": build},
        )

    def resolve_weapon_skill(
        self,
        target: str,
        sheet: Optional[CharacterSheet] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """将武器/攻击目标解析为 CoC7 斗殴或射击。"""
        cleaned = (target or "").strip()
        if not cleaned:
            return None, None
        if cleaned in ("斗殴", "射击"):
            return cleaned, "exact"
        cleaned_l = cleaned.lower()
        for alias_k, canonical in _COC_WEAPON_ALIASES.items():
            if alias_k.lower() == cleaned_l:
                return canonical, "alias"
        for alias_k in sorted(_COC_WEAPON_ALIASES.keys(), key=len, reverse=True):
            if len(alias_k) >= 2 and alias_k.lower() in cleaned_l:
                return _COC_WEAPON_ALIASES[alias_k], "fuzzy"
        matches = difflib.get_close_matches(cleaned, list(_COC_WEAPON_ALIASES.keys()), n=1, cutoff=0.6)
        if matches:
            return _COC_WEAPON_ALIASES[matches[0]], "fuzzy"
        return None, None

    # -------------------- 检定结算 --------------------
    def _lookup_target(self, req: CheckRequest, sheet: Optional[CharacterSheet]) -> int:
        """解析基础目标值（优先技能，其次属性/资源，否则回退 dc 或默认 50）。"""
        if req.kind == "sanity":
            if sheet and "SAN" in sheet.resources:
                return sheet.resources["SAN"].current
            if sheet and "POW" in sheet.attributes:
                return sheet.attributes["POW"]
            return req.dc if req.dc is not None else 50
        if req.kind == "luck":
            if sheet and "LUCK" in sheet.resources:
                return sheet.resources["LUCK"].current
            return req.dc if req.dc is not None else 50

        target_name = req.target.strip()
        if req.kind == "attack" and target_name:
            w_skill, _ = self.resolve_weapon_skill(target_name, sheet)
            if w_skill:
                target_name = w_skill

        if sheet is not None and target_name:
            sk = _find_key_case_insensitive(sheet.skills, target_name)
            if sk is not None:
                return sheet.skills[sk]
            canon_sk, _ = self.resolve_canonical_skill(target_name, sheet)
            if canon_sk is not None:
                sk2 = _find_key_case_insensitive(sheet.skills, canon_sk)
                if sk2 is not None:
                    return sheet.skills[sk2]
            alias = _ATTR_ALIAS.get(target_name, target_name)
            ak = _find_key_case_insensitive(sheet.attributes, alias)
            if ak is not None:
                return sheet.attributes[ak]
            rk = _find_key_case_insensitive(sheet.resources, alias)
            if rk is not None:
                return sheet.resources[rk].current
        if req.dc is not None:
            return req.dc
        return _COC_BASE_SKILLS.get(target_name, 50)

    def _classify_d100(self, rolled: int, base_target: int, difficulty: str) -> tuple[str, bool, int]:
        """按 CoC 7e 判定 d100 结果，返回 (outcome, success, threshold)。"""
        if difficulty == "extreme":
            threshold = base_target // 5
        elif difficulty == "hard":
            threshold = base_target // 2
        else:
            threshold = base_target

        if rolled == 1:
            return "critical", True, threshold
        if rolled == 100 or (base_target < 50 and rolled >= 96):
            return "fumble", False, threshold
        if rolled > threshold:
            return "failure", False, threshold
        if rolled <= base_target // 5:
            return "extreme", True, threshold
        if rolled <= base_target // 2:
            return "hard", True, threshold
        return "success", True, threshold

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

        # 伤害骰直接掷表达式
        if req.kind == "damage":
            expr = req.dice or "1d4"
            total, detail = roll(expr, rng=rng)
            equip_bonus, breakdown = compute_equipment_modifiers(
                req, sheet, assets=assets, scene_location=scene_location, resolved_target=resolved_target
            )
            total += req.modifier + equip_bonus
            mod_text = f"{req.modifier:+d}" if req.modifier else ""
            equip_note = format_modifier_breakdown(breakdown)
            return CheckResult(
                request=req,
                rolls=[total],
                total=total,
                target_value=None,
                outcome="success",
                success=True,
                detail=f"{req.actor} 伤害掷骰：{detail}{mod_text}（总计 {total}）{equip_note}",
                modifier_breakdown=breakdown,
            )

        # 自定义骰
        if req.kind == "custom" and req.dice:
            total, detail = roll(req.dice, rng=rng)
            total += req.modifier
            ok = total >= req.dc if req.dc is not None else True
            return CheckResult(
                request=req,
                rolls=[total],
                total=total,
                target_value=req.dc,
                outcome="success" if ok else "failure",
                success=ok,
                detail=f"{req.actor} 掷骰：{detail}{f'{req.modifier:+d}' if req.modifier else ''}",
            )

        equip_bonus, breakdown = (0, [])
        if req.kind != "sanity":
            equip_bonus, breakdown = compute_equipment_modifiers(
                req, sheet, assets=assets, scene_location=scene_location, resolved_target=resolved_target
            )

        base_target = max(1, min(99, self._lookup_target(req, sheet) + req.modifier + equip_bonus))
        bonus = 1 if req.advantage in ("bonus", "advantage") else 0
        penalty = 1 if req.advantage in ("penalty", "disadvantage") else 0
        rolled, candidates, roll_detail = roll_d100_bonus_penalty(bonus=bonus, penalty=penalty, rng=rng)

        # 理智检定（按成功/失败损失扣减 SAN）
        if req.kind == "sanity":
            outcome, success, threshold = self._classify_d100(rolled, base_target, "regular")
            loss_spec = (req.dice or "0/1d4").strip()
            parts = loss_spec.split("/", 1)
            ok_expr = parts[0].strip() if parts else "0"
            fail_expr = parts[1].strip() if len(parts) > 1 else ok_expr

            if outcome == "fumble":
                loss = max_value_expr(fail_expr)
                loss_detail = f"大失败取最大损失 {fail_expr}={loss}"
            elif success:
                loss, loss_detail = eval_value_expr(ok_expr, rng=rng)
                loss = abs(loss)
            else:
                loss, loss_detail = eval_value_expr(fail_expr, rng=rng)
                loss = abs(loss)

            applied = []
            if sheet is not None and loss > 0:
                msg = self.apply_change(
                    sheet,
                    SheetChange(actor=sheet.name, stat="SAN", op="add", value=f"-{loss}"),
                    rng=rng,
                )
                applied.append(msg)

            label = "成功" if success else ("大失败" if outcome == "fumble" else "失败")
            detail = (
                f"{req.actor} 理智检定（目标 {threshold}）：{roll_detail} → {label}，"
                f"理智损失 {loss}（{loss_detail}）"
            )
            if applied:
                detail += f"；{'；'.join(applied)}"
            return CheckResult(
                request=req,
                rolls=candidates,
                total=rolled,
                target_value=threshold,
                outcome=outcome,
                success=success,
                detail=detail,
                applied=applied,
            )

        # 常规技能 / 属性 / 幸运 / 攻击检定
        outcome, success, threshold = self._classify_d100(rolled, base_target, req.difficulty)
        outcome_label = {
            "critical": "大成功",
            "extreme": "极难成功",
            "hard": "困难成功",
            "success": "成功",
            "failure": "失败",
            "fumble": "大失败",
        }[outcome]
        diff_label = _DIFFICULTY_LABEL.get(req.difficulty, "常规")
        target_name = req.target or ("幸运" if req.kind == "luck" else "检定")
        equip_note = format_modifier_breakdown(breakdown)
        detail = (
            f"{req.actor} {target_name}（{diff_label}，目标 {threshold}）："
            f"{roll_detail} → {outcome_label}{equip_note}"
        )
        return CheckResult(
            request=req,
            rolls=candidates,
            total=rolled,
            target_value=threshold,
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
        desc, res_key, delta = apply_generic_change(sheet, change, rng=rng)
        if not desc:
            return ""
        notes = [desc]
        if res_key == "HP" and sheet.resources["HP"].current == 0:
            if _ensure_condition(sheet, "濒死"):
                notes.append("HP 归零，附加状态「濒死」")
        if res_key == "SAN":
            if sheet.resources["SAN"].current == 0:
                if _ensure_condition(sheet, "永久疯狂"):
                    notes.append("SAN 归零，附加状态「永久疯狂」")
            elif delta <= -5:
                notes.append("单次 SAN 损失≥5，触发「临时疯狂」检定/症状提示")
        return "；".join(notes)

    def valid_attributes(self, sheet: Optional[CharacterSheet] = None) -> List[str]:
        base = ["STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU"]
        if sheet is not None:
            for k in sheet.attributes:
                if k not in base:
                    base.append(k)
        return base

    def valid_skills(self, sheet: Optional[CharacterSheet] = None) -> List[str]:
        merged = list(_COC_BASE_SKILLS.keys())
        if sheet is not None:
            for k in sheet.skills:
                if k not in merged:
                    merged.append(k)
        return merged

    def skill_aliases(self) -> Dict[str, str]:
        return dict(_COC_SKILL_ALIASES)

    def attribute_aliases(self) -> Dict[str, str]:
        return {k: v for k, v in _ATTR_ALIAS.items() if v not in ("LUCK", "SAN")}

    # -------------------- Prompt 文本 --------------------
    def prompt_rules(self) -> str:
        skill_list = "、".join(_COC_BASE_SKILLS.keys())
        return (
            "规则集：克苏鲁的呼唤 7e（精简）。"
            "核心判定为 d100 ≤ 目标值：困难=目标//2，极难=目标//5；1 为大成功，"
            "100（目标<50 时 96–100）为大失败；支持 bonus（奖励骰）/penalty（惩罚骰）。"
            "当角色进行有风险的调查、说服、潜行、闪避、战斗或直面不可名状事物时，"
            "请在 check_requests 中发起检定（技能/属性/幸运/理智）；"
            "理智检定设 kind='sanity' 并给出 dice='成功损失/失败损失'（如 '1/1d6' 或 '0/1d3'）。"
            f"\n标准技能清单：{skill_list}。"
            "\n硬性约束：发起技能检定时 target 必须从角色表已有技能或上述标准技能中选择，严禁凭空编造不存在的技能名。"
            "不要代替玩家掷骰。"
        )

    def sheet_summary(self, sheet: CharacterSheet) -> str:
        res_parts = [f"{k} {v.current}/{v.max}" for k, v in sheet.resources.items()]
        attr_parts = [f"{k}:{v}" for k, v in sheet.attributes.items()]
        top_skills = sorted(sheet.skills.items(), key=lambda kv: -kv[1])[:16]
        skill_parts = [f"{k}:{v}" for k, v in top_skills]
        lines = [f"{sheet.name}｜" + " ".join(res_parts)]
        if attr_parts:
            lines.append("  属性：" + " ".join(attr_parts))
        if skill_parts:
            lines.append("  主要技能：" + " ".join(skill_parts))
        if sheet.conditions:
            lines.append("  状态：" + "、".join(sheet.conditions))
        if sheet.inventory:
            lines.append("  物品：" + "、".join(sheet.inventory[:10]))
        return "\n".join(lines)
