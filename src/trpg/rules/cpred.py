"""赛博朋克 RED（精简）规则集：1d10+属性+技能 vs DV、爆骰/坏骰、重伤与死亡豁免、人性流失。"""

import math
import random
import re
from typing import Dict, List, Optional, Tuple

from ..models import CharacterSheet, CheckRequest, CheckResult, Resource, SheetChange
from .base import Ruleset, _ensure_condition, _find_key_case_insensitive, apply_generic_change

# -------------------- 规则常量与映射 --------------------

_STATS: Tuple[str, ...] = ("INT", "REF", "DEX", "TECH", "COOL", "WILL", "LUCK", "MOVE", "BODY", "EMP")

_ATTR_ALIAS: Dict[str, str] = {
    "智力": "INT",
    "反应": "REF",
    "敏捷": "DEX",
    "技术": "TECH",
    "冷静": "COOL",
    "意志": "WILL",
    "幸运": "LUCK",
    "移动": "MOVE",
    "体格": "BODY",
    "共情": "EMP",
}

# 技能到关联属性的映射（原创精简表）
_SKILL_STAT: Dict[str, str] = {
    # INT
    "感知": "INT",
    "教育": "INT",
    "本地通": "INT",
    "图书馆检索": "INT",
    "推理": "INT",
    # DEX
    "躲避": "DEX",
    "格斗": "DEX",
    "近战武器": "DEX",
    "运动": "DEX",
    "隐匿": "DEX",
    # REF
    "手枪": "REF",
    "长枪": "REF",
    "自动射击": "REF",
    "驾驶": "REF",
    # COOL
    "说服": "COOL",
    "街头智慧": "COOL",
    "贿赂": "COOL",
    "审讯": "COOL",
    "表演": "COOL",
    # EMP
    "人性洞察": "EMP",
    "交谈": "EMP",
    # WILL
    "专注": "WILL",
    "抗拒酷刑药物": "WILL",
    # TECH
    "急救": "TECH",
    "基础科技": "TECH",
    "电子安防": "TECH",
    "开锁": "TECH",
    "赛博科技": "TECH",
}

_CPRED_SKILL_ALIASES: Dict[str, str] = {
    "侦查": "感知",
    "察觉": "感知",
    "观察": "感知",
    "搜索": "感知",
    "搜查": "感知",
    "潜行": "隐匿",
    "潜伏": "隐匿",
    "闪避": "躲避",
    "黑客": "电子安防",
    "骇入": "电子安防",
    "黑入": "电子安防",
    "黑客入侵": "电子安防",
    "网络侵入": "电子安防",
    "网络入侵": "电子安防",
    "入侵": "电子安防",
    "破解": "电子安防",
    "解码": "电子安防",
    "射击": "手枪",
    "枪械": "手枪",
    "步枪": "长枪",
    "狙击": "长枪",
    "近战": "近战武器",
    "刀剑": "近战武器",
    "肉搏": "格斗",
    "拳击": "格斗",
    "洞察": "人性洞察",
    "心理学": "人性洞察",
    "读心": "人性洞察",
    "医疗": "急救",
    "治疗": "急救",
    "医术": "急救",
    "修理": "基础科技",
    "维修": "基础科技",
    "机械": "基础科技",
    "工程": "基础科技",
    "义体": "赛博科技",
    "义体维修": "赛博科技",
    "话术": "交谈",
    "社交": "交谈",
    "聊天": "交谈",
    "游说": "说服",
    "劝说": "说服",
    "交涉": "说服",
    "调查": "推理",
    "搜证": "推理",
    "分析": "推理",
    "图书馆": "图书馆检索",
    "查资料": "图书馆检索",
    "检索": "图书馆检索",
    "街头": "街头智慧",
    "门道": "街头智慧",
    "开锁术": "开锁",
    "撬锁": "开锁",
    "开车": "驾驶",
    "飙车": "驾驶",
}

_BASIC_SKILLS: Tuple[str, ...] = (
    "感知", "躲避", "运动", "格斗", "专注", "交谈",
    "教育", "人性洞察", "本地通", "说服", "隐匿",
)

_WEAPON_SKILLS: Tuple[str, ...] = ("手枪", "长枪", "自动射击", "格斗", "近战武器")

_DIFFICULTY_DV: Dict[str, int] = {
    "regular": 13,
    "hard": 17,
    "extreme": 21,
}

_DICE_EXPR_RE = re.compile(r"^\s*(\d+)?\s*[dD]\s*(\d+)\s*([+-]\s*\d+)?\s*$")


def _roll_expr_direct(expr: str, rng: random.Random) -> Tuple[List[int], int, int, str]:
    """直接调用 rng.randint 掷 NdS[+/-M]，返回 (逐骰列表, 修正值, 总计, 明细文本)。"""
    m = _DICE_EXPR_RE.match(expr or "")
    if not m:
        raise ValueError(f"无法解析骰子记法：{expr!r}")
    count = max(1, min(50, int(m.group(1) or 1)))
    sides = max(2, int(m.group(2)))
    mod = int(m.group(3).replace(" ", "")) if m.group(3) else 0
    dice = [rng.randint(1, sides) for _ in range(count)]
    total = sum(dice) + mod
    mod_text = f"{mod:+d}" if mod else ""
    detail = f"{count}d{sides}[{'+'.join(str(x) for x in dice)}]{mod_text}={total}"
    return dice, mod, total, detail


def _remove_condition(sheet: CharacterSheet, cond: str) -> bool:
    """若状态存在则移除，返回是否移除。"""
    if cond in sheet.conditions:
        sheet.conditions.remove(cond)
        return True
    return False


def _resolve_stat_key(target: str) -> Optional[str]:
    """将英文或中文属性名规范化为属性键。"""
    cleaned = (target or "").strip()
    if not cleaned:
        return None
    if cleaned in _ATTR_ALIAS:
        return _ATTR_ALIAS[cleaned]
    upper = cleaned.upper()
    if upper in _STATS:
        return upper
    return None


def _wound_penalty(sheet: Optional[CharacterSheet]) -> Tuple[int, str]:
    """根据当前 HP 返回 (伤势惩罚, 说明标签)。"""
    if sheet is None or "HP" not in sheet.resources:
        return 0, ""
    hp_res = sheet.resources["HP"]
    threshold = sheet.derived.get("重伤阈值", math.ceil(hp_res.max / 2))
    if hp_res.current <= 0:
        return -4, "致命伤-4"
    if hp_res.current <= threshold:
        return -2, "重伤-2"
    return 0, ""


class CyberpunkRedRuleset(Ruleset):
    """赛博朋克 RED 精简规则集（GM 主持）。"""

    id = "cpred"
    name = "赛博朋克 RED（精简）"
    gm_title = "GM"
    description = "1d10+属性+技能 vs DV、爆骰/坏骰、重伤与死亡豁免、人性流失，适合高科技低生活的街头冒险。"

    # -------------------- 角色表构建 --------------------
    def _build_derived(self, hp: int, body: int) -> Dict[str, int]:
        return {
            "重伤阈值": math.ceil(hp / 2),
            "死亡豁免": body,
            "死亡豁免惩罚": 0,
            "护甲SP_头部": 7,
            "护甲SP_躯干": 11,
        }

    def default_sheet(self, name: str) -> CharacterSheet:
        # 平衡分配，总计 62 点
        attrs = {
            "INT": 6,
            "REF": 7,
            "DEX": 6,
            "TECH": 5,
            "COOL": 6,
            "WILL": 6,
            "LUCK": 6,
            "MOVE": 6,
            "BODY": 7,
            "EMP": 7,
        }
        hp = 10 + 5 * math.ceil((attrs["BODY"] + attrs["WILL"]) / 2)
        hum = attrs["EMP"] * 10
        skills = {sk: (2 if sk in _BASIC_SKILLS else 0) for sk in _SKILL_STAT}
        skills["手枪"] = 4
        skills["感知"] = 4
        skills["躲避"] = 4
        skills["街头智慧"] = 3

        return CharacterSheet(
            name=name,
            ruleset=self.id,
            attributes=attrs,
            skills=skills,
            resources={
                "HP": Resource(current=hp, max=hp),
                "HUM": Resource(current=hum, max=hum),
                "LUCK": Resource(current=attrs["LUCK"], max=attrs["LUCK"]),
            },
            derived=self._build_derived(hp, attrs["BODY"]),
            inventory=["重型手枪", "轻型护甲夹克", "代理人终端", "急救喷雾"],
        )

    def random_sheet(self, name: str, rng: Optional[random.Random] = None) -> CharacterSheet:
        rng = rng or random.Random()
        attrs = {stat: 2 for stat in _STATS}
        remaining = 42  # 10*2 + 42 = 62 点
        while remaining > 0:
            candidates = [s for s in _STATS if attrs[s] < 8]
            pick = candidates[rng.randint(0, len(candidates) - 1)]
            attrs[pick] += 1
            remaining -= 1

        hp = 10 + 5 * math.ceil((attrs["BODY"] + attrs["WILL"]) / 2)
        hum = attrs["EMP"] * 10

        skills = {sk: (2 if sk in _BASIC_SKILLS else 0) for sk in _SKILL_STAT}
        all_skill_names = list(_SKILL_STAT.keys())
        extra_points = 20
        while extra_points > 0:
            candidates = [sk for sk in all_skill_names if skills[sk] < 6]
            pick = candidates[rng.randint(0, len(candidates) - 1)]
            skills[pick] += 1
            extra_points -= 1

        return CharacterSheet(
            name=name,
            ruleset=self.id,
            attributes=attrs,
            skills=skills,
            resources={
                "HP": Resource(current=hp, max=hp),
                "HUM": Resource(current=hum, max=hum),
                "LUCK": Resource(current=attrs["LUCK"], max=attrs["LUCK"]),
            },
            derived=self._build_derived(hp, attrs["BODY"]),
            inventory=["重型手枪", "轻型护甲夹克", "代理人终端", "急救喷雾"],
        )

    # -------------------- 检定结算 --------------------
    def _bonus_for(self, req: CheckRequest, sheet: Optional[CharacterSheet]) -> Tuple[int, str, bool]:
        """计算 (属性+技能加值, 构成说明, 是否未受训)。"""
        if sheet is None:
            return 0, "无角色表", False

        target = (req.target or "").strip()

        if req.kind == "luck":
            luck = sheet.attributes.get("LUCK", 0)
            return luck, f"LUCK({luck})", False

        if req.kind == "attack":
            skill_name = target if target in _WEAPON_SKILLS else "手枪"
            sk_key = _find_key_case_insensitive(sheet.skills, skill_name)
            sk_val = sheet.skills.get(sk_key, 0) if sk_key else 0
            stat_key = _SKILL_STAT.get(skill_name, "REF")
            stat_val = sheet.attributes.get(stat_key, 0)
            return stat_val + sk_val, f"{stat_key}({stat_val})+{skill_name}({sk_val})", sk_val == 0 and sk_key is None

        # 直接指定属性
        stat_key = _resolve_stat_key(target)
        if req.kind == "attribute" or (stat_key is not None and req.kind == "skill"):
            chosen = stat_key or "INT"
            val = sheet.attributes.get(chosen, 0)
            return val, f"{chosen}({val})", False

        if req.kind == "save":
            chosen = stat_key or "WILL"
            val = sheet.attributes.get(chosen, 0)
            return val, f"{chosen}({val})", False

        # 技能检定
        sk_key = _find_key_case_insensitive(sheet.skills, target)
        linked_stat = _SKILL_STAT.get(sk_key or target)
        if sk_key is not None:
            sk_val = sheet.skills[sk_key]
            stat_val = sheet.attributes.get(linked_stat, 0) if linked_stat else 0
            part = f"{linked_stat}({stat_val})+{sk_key}({sk_val})" if linked_stat else f"{sk_key}({sk_val})"
            return stat_val + sk_val, part, False

        # 未知技能：等级 0，若有已知关联属性则计入，标记未受训
        stat_val = sheet.attributes.get(linked_stat, 0) if linked_stat else 0
        part = f"{linked_stat}({stat_val})+未受训(0)" if linked_stat else "未受训(0)"
        return stat_val, part, True

    def _resolve_death_save(
        self,
        req: CheckRequest,
        sheet: Optional[CharacterSheet],
        rng: random.Random,
    ) -> CheckResult:
        """死亡豁免：d10 + 死亡豁免惩罚 < BODY 则存活，自然 10 必败；不受伤势惩罚影响。"""
        d10 = rng.randint(1, 10)
        penalty = sheet.derived.get("死亡豁免惩罚", 0) if sheet else 0
        body = sheet.attributes.get("BODY", 6) if sheet else 6
        total = d10 + penalty
        if d10 == 10:
            outcome, success, label = "fumble", False, "自然10·豁免失败"
        elif total < body:
            outcome, success, label = "success", True, "挺过"
        else:
            outcome, success, label = "failure", False, "豁免失败"

        pen_text = f"+惩罚{penalty}" if penalty else ""
        detail = (
            f"{req.actor} 死亡豁免（需 < BODY {body}）：1d10[{d10}]{pen_text}={total} → {label}"
        )
        return CheckResult(
            request=req,
            rolls=[d10],
            total=total,
            target_value=body,
            outcome=outcome,
            success=success,
            detail=detail,
        )

    def resolve(
        self,
        req: CheckRequest,
        sheet: Optional[CharacterSheet],
        rng: Optional[random.Random] = None,
    ) -> CheckResult:
        rng = rng or random.Random()

        # 伤害掷骰（≥2 个 6 点触发重创 +5）
        if req.kind == "damage":
            expr = req.dice or "2d6"
            dice, mod, base_total, roll_detail = _roll_expr_direct(expr, rng)
            sixes = sum(1 for d in dice if d == 6)
            crit_injury = sixes >= 2
            total = max(0, base_total + req.modifier + (5 if crit_injury else 0))
            mod_text = f"{req.modifier:+d}" if req.modifier else ""
            crit_text = "｜触发重创（≥2 个 6 点）+5 伤害" if crit_injury else ""
            detail = f"{req.actor} 伤害掷骰：{roll_detail}{mod_text}{crit_text}（总计 {total}，护甲SP由GM结算）"
            return CheckResult(
                request=req,
                rolls=dice,
                total=total,
                target_value=None,
                outcome="critical" if crit_injury else "success",
                success=True,
                detail=detail,
            )

        # 人性流失（镜像 CoC7 理智检定自动写回 applied 模式）
        if req.kind == "sanity":
            expr = req.dice or "2d6"
            dice, mod, base_total, roll_detail = _roll_expr_direct(expr, rng)
            loss = max(0, base_total + req.modifier)
            applied: List[str] = []
            if sheet is not None and loss > 0:
                msg = self.apply_change(
                    sheet,
                    SheetChange(actor=sheet.name, stat="HUM", op="add", value=f"-{loss}"),
                    rng=rng,
                )
                if msg:
                    applied.append(msg)
            detail = f"{req.actor} 人性流失：{roll_detail} → 损失 {loss} HUM"
            if applied:
                detail += f"；{'；'.join(applied)}"
            return CheckResult(
                request=req,
                rolls=dice,
                total=loss,
                target_value=None,
                outcome="failure" if loss > 0 else "success",
                success=loss == 0,
                detail=detail,
                applied=applied,
            )

        # 自定义骰
        if req.kind == "custom" and req.dice:
            dice, mod, base_total, roll_detail = _roll_expr_direct(req.dice, rng)
            total = base_total + req.modifier
            ok = total > req.dc if req.dc is not None else True
            return CheckResult(
                request=req,
                rolls=dice,
                total=total,
                target_value=req.dc,
                outcome="success" if ok else "failure",
                success=ok,
                detail=f"{req.actor} 掷骰：{roll_detail}{f'{req.modifier:+d}' if req.modifier else ''}",
            )

        # 死亡豁免
        if req.kind == "save" and req.target and ("死亡" in req.target or "death" in req.target.lower()):
            return self._resolve_death_save(req, sheet, rng)

        # 核心 d10 检定（爆骰/坏骰）
        d10 = rng.randint(1, 10)
        if d10 == 10:
            extra = rng.randint(1, 10)
            die_total = 10 + extra
            rolls = [10, extra]
            roll_desc = f"1d10[10]+爆骰[{extra}]={die_total}"
        elif d10 == 1:
            extra = rng.randint(1, 10)
            die_total = 1 - extra
            rolls = [1, extra]
            roll_desc = f"1d10[1]-坏骰[{extra}]={die_total}"
        else:
            die_total = d10
            rolls = [d10]
            roll_desc = f"1d10[{d10}]"

        bonus, bonus_desc, _ = self._bonus_for(req, sheet)
        wound_pen, wound_label = _wound_penalty(sheet)

        adv_mod = 0
        adv_note = ""
        if req.advantage in ("advantage", "bonus"):
            adv_mod = 2
            adv_note = "，环境优势+2（RED无优劣骰）"
        elif req.advantage in ("disadvantage", "penalty"):
            adv_mod = -2
            adv_note = "，环境劣势-2（RED无优劣骰）"

        total = die_total + bonus + req.modifier + adv_mod + wound_pen
        dv = req.dc if req.dc is not None else _DIFFICULTY_DV.get(req.difficulty, 13)
        success = total > dv  # 严格大于 DV，平手算失败

        if d10 == 10 and success:
            outcome, label = "critical", "爆骰·大成功"
        elif d10 == 1 and not success:
            outcome, label = "fumble", "坏骰·大失败"
        elif success:
            outcome, label = "success", "成功"
        else:
            outcome, label = "failure", "失败"

        mod_parts = [bonus_desc]
        if req.modifier:
            mod_parts.append(f"修正{req.modifier:+d}")
        if adv_mod:
            mod_parts.append(f"优劣{adv_mod:+d}")
        if wound_pen:
            mod_parts.append(wound_label)

        target_name = req.target or ("幸运" if req.kind == "luck" else req.kind)
        detail = (
            f"{req.actor} {target_name}（需 > DV {dv}）：{roll_desc} + {' '.join(mod_parts)} = {total} → {label}{adv_note}"
        )
        return CheckResult(
            request=req,
            rolls=rolls,
            total=total,
            target_value=dv,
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

        if res_key == "HP":
            hp_res = sheet.resources["HP"]
            threshold = sheet.derived.get("重伤阈值", math.ceil(hp_res.max / 2))
            if hp_res.current == 0:
                _remove_condition(sheet, "重伤")
                if _ensure_condition(sheet, "致命伤"):
                    notes.append("HP 归零，附加状态「致命伤」（需进行死亡豁免）")
            elif hp_res.current <= threshold:
                _remove_condition(sheet, "致命伤")
                if _ensure_condition(sheet, "重伤"):
                    notes.append(f"HP≤{threshold}，附加状态「重伤」（行动-2）")
            else:
                removed_heavy = _remove_condition(sheet, "重伤")
                removed_mortal = _remove_condition(sheet, "致命伤")
                if removed_heavy or removed_mortal:
                    notes.append("伤势好转，移除重伤/致命伤状态")

        if res_key == "HUM":
            hum_cur = sheet.resources["HUM"].current
            new_emp = hum_cur // 10
            old_emp = sheet.attributes.get("EMP", new_emp)
            if new_emp != old_emp:
                sheet.attributes["EMP"] = new_emp
                notes.append(f"EMP {old_emp}→{new_emp}")
            if hum_cur <= 0:
                if _ensure_condition(sheet, "赛博精神病"):
                    notes.append("HUM 归零，附加状态「赛博精神病」")

        return "；".join(notes)

    def valid_attributes(self, sheet: Optional[CharacterSheet] = None) -> List[str]:
        base = list(_STATS)
        if sheet is not None:
            for k in sheet.attributes:
                if k not in base:
                    base.append(k)
        return base

    def valid_skills(self, sheet: Optional[CharacterSheet] = None) -> List[str]:
        merged = list(_SKILL_STAT.keys())
        if sheet is not None:
            for k in sheet.skills:
                if k not in merged:
                    merged.append(k)
        return merged

    def skill_aliases(self) -> Dict[str, str]:
        return dict(_CPRED_SKILL_ALIASES)

    def attribute_aliases(self) -> Dict[str, str]:
        return dict(_ATTR_ALIAS)

    # -------------------- Prompt 文本 --------------------
    def prompt_rules(self) -> str:
        skill_list = "、".join(_SKILL_STAT.keys())
        return (
            "规则集：赛博朋克 RED（精简）。"
            "核心检定为 1d10 + 属性 + 技能等级 + 修正 + 伤势惩罚 vs DV，**必须严格大于 DV 才算成功**（平手失败）。"
            "参考 DV：简单 9 / 日常 13 / 困难 15 / 专业 17 / 英雄 21 / 非凡 24 / 传奇 29。"
            "掷出自然 10 再加 1d10（爆骰，若成功为大成功）；自然 1 再减 1d10（坏骰，若失败为大失败）。"
            "重伤（0 < HP ≤ 重伤阈值）所有检定 -2；致命伤（HP=0）所有检定 -4 且每回合需死亡豁免。"
            "死亡豁免用 kind='save' 且 target='死亡豁免'（d10 + 死亡豁免惩罚 < BODY 为挺过，自然 10 必败；每次存活后由你在 sheet_changes 中将「死亡豁免惩罚」+1，失败后才标记状态「死亡」）。"
            "攻击用 kind='attack'（dc 为距离 DV，通常 13–20），伤害用 kind='damage' 与 dice 表达式（如 '2d6'，≥2 个 6 点触发重创 +5 伤害；护甲 SP 扣减与击穿后 SP-1 由你在 sheet_changes 中结算）。"
            "人性流失（安装义体或目击惨剧）用 kind='sanity' 并给出 dice（如 '2d6'）。"
            "优势/劣势分别以 ±2 修正结算。"
            f"\n标准技能清单：{skill_list}。"
            "\n硬性约束：发起技能检定时 target 必须从角色表已有技能或上述标准技能中选择，严禁凭空编造不存在的技能名。"
            "不要代替玩家掷骰。"
        )

    def sheet_summary(self, sheet: CharacterSheet) -> str:
        res_parts = [f"{k} {v.current}/{v.max}" for k, v in sheet.resources.items()]
        der_parts = [f"{k}:{v}" for k, v in sheet.derived.items()]
        attr_parts = [f"{k}:{v}" for k, v in sheet.attributes.items()]
        lines = [f"{sheet.name}｜" + " ".join(res_parts + der_parts)]
        if attr_parts:
            lines.append("  属性：" + " ".join(attr_parts))
        trained = [(k, v) for k, v in sheet.skills.items() if v > 0]
        if trained:
            trained.sort(key=lambda kv: (-kv[1], kv[0]))
            lines.append("  已训技能：" + " ".join(f"{k}:{v}" for k, v in trained))
        if sheet.conditions:
            lines.append("  状态：" + "、".join(sheet.conditions))
        if sheet.inventory:
            lines.append("  装备/物品：" + "、".join(sheet.inventory[:10]))
        return "\n".join(lines)


class CyberpunkRed2049Ruleset(CyberpunkRedRuleset):
    """赛博朋克 RED（2049）：复用 RED 精简机制，默认使用《潜龙腾渊》2049 世界 Wiki。"""

    id = "cpred2049"
    name = "赛博朋克 RED（2049）"
    gm_title = "GM"
    description = (
        "沿用赛博朋克 RED（精简）的检定、建卡、伤势与人性机制；"
        "默认世界观为《赛博朋克：潜龙腾渊》2049。"
    )
