"""赛博朋克 RED（精简）规则集：1d10+属性+技能 vs DV、爆骰/坏骰、重伤与死亡豁免、人性流失。"""

import difflib
import math
import random
import re
from typing import Any, Dict, List, Optional, Tuple

from ..assets import compute_equipment_modifiers, format_modifier_breakdown
from ..models import CharacterSheet, CheckRequest, CheckResult, Resource, SheetChange, TrackedAsset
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
    # 感知（注意：RED 中「侦察/侦查」统一映射至感知）
    "侦察": "感知",
    "侦查": "感知",
    "勘察": "感知",
    "勘查": "感知",
    "探查": "感知",
    "警戒": "感知",
    "盯梢": "感知",
    "巡查": "感知",
    "察觉": "感知",
    "观察": "感知",
    "搜索": "感知",
    "搜查": "感知",
    "搜寻": "感知",
    "环顾": "感知",
    "扫视": "感知",
    "耳力": "感知",
    "窃听": "感知",
    "偷听": "感知",
    "聆听": "感知",
    "听觉": "感知",
    # 隐匿
    "匿踪": "隐匿",
    "隐蔽": "隐匿",
    "猫步": "隐匿",
    "潜行": "隐匿",
    "潜伏": "隐匿",
    "跟踪": "隐匿",
    "尾随": "隐匿",
    "藏匿": "隐匿",
    # 躲避
    "闪避": "躲避",
    "躲闪": "躲避",
    "闪躲": "躲避",
    "招架": "躲避",
    "翻滚": "躲避",
    "规避": "躲避",
    "格挡": "躲避",
    # 电子安防 / 黑客
    "骇客": "电子安防",
    "黑客": "电子安防",
    "网安": "电子安防",
    "拆弹": "电子安防",
    "黑进": "电子安防",
    "系统入侵": "电子安防",
    "骇入": "电子安防",
    "黑入": "电子安防",
    "黑客入侵": "电子安防",
    "网络侵入": "电子安防",
    "网络入侵": "电子安防",
    "入侵": "电子安防",
    "破解": "电子安防",
    "解码": "电子安防",
    "破译": "电子安防",
    "电子战": "电子安防",
    # 武器技能
    "射击": "手枪",
    "枪械": "手枪",
    "开枪": "手枪",
    "点射": "手枪",
    "左轮": "手枪",
    "重型手枪": "手枪",
    "步枪": "长枪",
    "长步枪": "长枪",
    "突击步枪": "长枪",
    "狙击": "长枪",
    "狙击枪": "长枪",
    "狙击步枪": "长枪",
    "霰弹枪": "长枪",
    "散弹枪": "长枪",
    "卡宾枪": "长枪",
    "猎枪": "长枪",
    "冲锋枪": "手枪",
    "机枪": "自动射击",
    "自动步枪": "自动射击",
    "连发": "自动射击",
    "扫射": "自动射击",
    "近战": "近战武器",
    "刀剑": "近战武器",
    "冷兵器": "近战武器",
    "武士刀": "近战武器",
    "长刀": "近战武器",
    "匕首": "近战武器",
    "小刀": "近战武器",
    "斧": "近战武器",
    "撬棍": "近战武器",
    "球棒": "近战武器",
    "铁棍": "近战武器",
    "肉搏": "格斗",
    "拳击": "格斗",
    "徒手": "格斗",
    "拳头": "格斗",
    "踢": "格斗",
    "武术": "格斗",
    "擒拿": "格斗",
    # 人性洞察 / 交谈 / 说服 / 审讯
    "洞察": "人性洞察",
    "心理学": "人性洞察",
    "读心": "人性洞察",
    "察言观色": "人性洞察",
    "测谎": "人性洞察",
    "话术": "交谈",
    "套话": "交谈",
    "忽悠": "交谈",
    "诈唬": "交谈",
    "社交": "交谈",
    "聊天": "交谈",
    "游说": "说服",
    "劝说": "说服",
    "交涉": "说服",
    "谈判": "说服",
    "胁迫": "审讯",
    "威胁": "审讯",
    "威吓": "审讯",
    "恐吓": "审讯",
    "逼供": "审讯",
    # 医疗 / 科技
    "医疗": "急救",
    "治疗": "急救",
    "医术": "急救",
    "包扎": "急救",
    "止血": "急救",
    "外科": "急救",
    "验尸": "急救",
    "抢救": "急救",
    "修理": "基础科技",
    "维修": "基础科技",
    "机械": "基础科技",
    "工程": "基础科技",
    "义体": "赛博科技",
    "义体维修": "赛博科技",
    # 调查 / 资料 / 街头 / 开锁 / 驾驶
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

# 武器/攻击目标 -> RED 规范武器技能（严禁把步枪等长枪默认回退至手枪）
_CPRED_WEAPON_ALIASES: Dict[str, str] = {
    # 长枪
    "长枪": "长枪",
    "步枪": "长枪",
    "突击步枪": "长枪",
    "狙击枪": "长枪",
    "狙击步枪": "长枪",
    "长步枪": "长枪",
    "狙击": "长枪",
    "霰弹枪": "长枪",
    "散弹枪": "长枪",
    "卡宾枪": "长枪",
    "猎枪": "长枪",
    "栓动步枪": "长枪",
    "精确步枪": "长枪",
    "反器材步枪": "长枪",
    "弓": "长枪",
    "弩": "长枪",
    # 手枪
    "手枪": "手枪",
    "左轮": "手枪",
    "重型手枪": "手枪",
    "中型手枪": "手枪",
    "超重型手枪": "手枪",
    "微冲": "手枪",
    "微冲(单发)": "手枪",
    "袖珍手枪": "手枪",
    "智能手枪": "手枪",
    "电磁手枪": "手枪",
    "开枪": "手枪",
    "点射": "手枪",
    # 自动射击
    "自动射击": "自动射击",
    "冲锋枪": "手枪",
    "机枪": "自动射击",
    "轻机枪": "自动射击",
    "重机枪": "自动射击",
    "自动步枪": "自动射击",
    "连发": "自动射击",
    "扫射": "自动射击",
    "全自动": "自动射击",
    "压制射击": "自动射击",
    # 近战武器
    "近战武器": "近战武器",
    "武士刀": "近战武器",
    "长刀": "近战武器",
    "短刀": "近战武器",
    "匕首": "近战武器",
    "小刀": "近战武器",
    "砍刀": "近战武器",
    "直刀": "近战武器",
    "斧": "近战武器",
    "战斧": "近战武器",
    "手斧": "近战武器",
    "撬棍": "近战武器",
    "球棒": "近战武器",
    "棒球棍": "近战武器",
    "铁棍": "近战武器",
    "甩棍": "近战武器",
    "警棍": "近战武器",
    "近战": "近战武器",
    "刀剑": "近战武器",
    "冷兵器": "近战武器",
    "电击棒": "近战武器",
    "热能刃": "近战武器",
    "螳螂刀": "近战武器",
    # 格斗
    "格斗": "格斗",
    "拳头": "格斗",
    "徒手": "格斗",
    "肉搏": "格斗",
    "踢": "格斗",
    "拳击": "格斗",
    "擒拿": "格斗",
    "摔跤": "格斗",
    "武术": "格斗",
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

    def resolve_weapon_skill(
        self,
        target: str,
        sheet: Optional[CharacterSheet] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """将武器/攻击目标解析为 RED 五类规范武器技能（手枪/长枪/自动射击/近战武器/格斗）。"""
        cleaned = (target or "").strip()
        if not cleaned:
            return None, None
        if any(x in cleaned for x in ("扫射", "自动射击", "全自动", "连发")):
            return "自动射击", "alias"
        if "冲锋枪" in cleaned:
            return "手枪", "alias"
        if cleaned in _WEAPON_SKILLS:
            return cleaned, "exact"
        cleaned_l = cleaned.lower()
        for alias_k, canonical in _CPRED_WEAPON_ALIASES.items():
            if alias_k.lower() == cleaned_l:
                return canonical, "alias"
        for alias_k, canonical in _CPRED_SKILL_ALIASES.items():
            if alias_k.lower() == cleaned_l and canonical in _WEAPON_SKILLS:
                return canonical, "alias"
        for w in sorted(_WEAPON_SKILLS, key=len, reverse=True):
            if len(w) >= 2 and w.lower() in cleaned_l:
                return w, "fuzzy"
        for alias_k in sorted(_CPRED_WEAPON_ALIASES.keys(), key=len, reverse=True):
            if len(alias_k) >= 2 and alias_k.lower() in cleaned_l:
                return _CPRED_WEAPON_ALIASES[alias_k], "fuzzy"
        matches = difflib.get_close_matches(cleaned, list(_CPRED_WEAPON_ALIASES.keys()), n=1, cutoff=0.6)
        if matches:
            return _CPRED_WEAPON_ALIASES[matches[0]], "fuzzy"
        return None, None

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
            resolved_weapon, _ = self.resolve_weapon_skill(target, sheet)
            if resolved_weapon is not None:
                skill_name = resolved_weapon
            elif not target:
                skill_name = "手枪"
            else:
                direct_sk = _find_key_case_insensitive(sheet.skills, target)
                if direct_sk is not None:
                    skill_name = direct_sk
                else:
                    canon_sk, _ = self.resolve_canonical_skill(target, sheet)
                    skill_name = canon_sk or target
            sk_key = _find_key_case_insensitive(sheet.skills, skill_name)
            sk_val = sheet.skills.get(sk_key, 0) if sk_key else 0
            stat_key = _SKILL_STAT.get(skill_name, "REF")
            stat_val = sheet.attributes.get(stat_key, 0)
            untrained = sk_key is None and sk_val == 0
            label_part = f"{skill_name}({sk_val})" if not untrained else f"{skill_name}(未受训0)"
            return stat_val + sk_val, f"{stat_key}({stat_val})+{label_part}", untrained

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

        # 技能检定（先精确，再同义词/模糊回退）
        sk_key = _find_key_case_insensitive(sheet.skills, target)
        if sk_key is None and target:
            canon_sk, _ = self.resolve_canonical_skill(target, sheet)
            if canon_sk is not None:
                sk_key = _find_key_case_insensitive(sheet.skills, canon_sk)
                if sk_key is None:
                    target = canon_sk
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

    def check_parts(self, req, sheet, assets, scene_location, resolved_target):
        """检定与装备界面共用，排除本次临时修正和骰点。"""
        if sheet and '有效力量' in sheet.derived:
            adj = sheet.derived
            physical = {k:sheet.attributes[k] + adj.get(k+'修正',0) for k in ('REF','DEX')}
            physical['MOVE'] = sheet.attributes['MOVE'] + adj['移动修正']
            if req.kind == 'attribute' and req.target.upper() in ('BODY','体格','力量'):
                physical['BODY'] = adj['有效力量']
            sheet = sheet.model_copy(update={'attributes':{**sheet.attributes,**physical}})
        bonus, bonus_desc, untrained = self._bonus_for(req, sheet)
        wound_pen, wound_label = _wound_penalty(sheet)
        equip_bonus, breakdown = compute_equipment_modifiers(
            req, sheet, assets=assets, scene_location=scene_location, resolved_target=resolved_target
        )

        return bonus, bonus_desc, wound_pen, wound_label, equip_bonus, breakdown, untrained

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

        # 伤害掷骰（≥2 个 6 点触发重创 +5）
        if req.kind == "damage":
            expr = req.dice or "2d6"
            dice, mod, base_total, roll_detail = _roll_expr_direct(expr, rng)
            sixes = sum(1 for d in dice if d == 6)
            crit_injury = sixes >= 2
            equip_bonus, breakdown = compute_equipment_modifiers(
                req, sheet, assets=assets, scene_location=scene_location, resolved_target=resolved_target
            )
            total = max(0, base_total + req.modifier + equip_bonus + (5 if crit_injury else 0))
            mod_text = f"{req.modifier:+d}" if req.modifier else ""
            crit_text = "｜触发重创（≥2 个 6 点）+5 伤害" if crit_injury else ""
            equip_note = format_modifier_breakdown(breakdown)
            detail = f"{req.actor} 伤害掷骰：{roll_detail}{mod_text}{crit_text}（总计 {total}，护甲SP由GM结算）{equip_note}"
            return CheckResult(
                request=req,
                rolls=dice,
                total=total,
                target_value=None,
                outcome="critical" if crit_injury else "success",
                success=True,
                detail=detail,
                modifier_breakdown=breakdown,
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

        bonus, bonus_desc, wound_pen, wound_label, equip_bonus, breakdown, untrained = self.check_parts(
            req, sheet, assets, scene_location, resolved_target)

        adv_mod = 0
        adv_note = ""
        if req.advantage in ("advantage", "bonus"):
            adv_mod = 2
            adv_note = "，环境优势+2（RED无优劣骰）"
        elif req.advantage in ("disadvantage", "penalty"):
            adv_mod = -2
            adv_note = "，环境劣势-2（RED无优劣骰）"

        total = die_total + bonus + req.modifier + equip_bonus + adv_mod + wound_pen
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
        if equip_bonus:
            mod_parts.append(f"装备{equip_bonus:+d}")
        if adv_mod:
            mod_parts.append(f"优劣{adv_mod:+d}")
        if wound_pen:
            mod_parts.append(wound_label)

        target_name = req.target or ("幸运" if req.kind == "luck" else req.kind)
        equip_note = format_modifier_breakdown(breakdown)
        detail = (
            f"{req.actor} {target_name}（需 > DV {dv}）：{roll_desc} + {' '.join(mod_parts)} = {total} → {label}{adv_note}{equip_note}"
        )
        return CheckResult(
            request=req,
            rolls=rolls,
            total=total,
            target_value=dv,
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


# -------------------- 职业建卡模板与预算校验（ENH-004） --------------------

CPRED_ROLE_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "solo": {
        "id": "solo",
        "name": "Solo",
        "cn_name": "独狼",
        "role_ability": "战斗觉知",
        "description": "致命的雇佣兵与战术专家，擅长枪械、近战与战场态势感知。",
        "attributes": {
            "INT": 5, "REF": 8, "DEX": 7, "TECH": 4, "COOL": 6,
            "WILL": 6, "LUCK": 6, "MOVE": 7, "BODY": 8, "EMP": 5,
        },
        "skill_bonuses": {
            "手枪": 3, "长枪": 4, "自动射击": 2, "近战武器": 3,
            "感知": 2, "躲避": 2, "格斗": 2, "隐匿": 2,
        },
        "inventory": ["突击步枪", "重型手枪", "轻型护甲夹克", "代理人终端", "急救喷雾"],
    },
    "netrunner": {
        "id": "netrunner",
        "name": "Netrunner",
        "cn_name": "黑客",
        "role_ability": "网络接口",
        "description": "穿梭于赛博空间的数据潜行者，精于渗透安防系统与情报检索。",
        "attributes": {
            "INT": 8, "REF": 6, "DEX": 6, "TECH": 8, "COOL": 6,
            "WILL": 6, "LUCK": 6, "MOVE": 5, "BODY": 5, "EMP": 6,
        },
        "skill_bonuses": {
            "电子安防": 4, "基础科技": 3, "图书馆检索": 3, "推理": 3,
            "赛博科技": 2, "感知": 2, "躲避": 1, "手枪": 2,
        },
        "inventory": ["轻型手枪", "神经接入舱", "轻型护甲夹克", "代理人终端"],
    },
    "tech": {
        "id": "tech",
        "name": "Tech",
        "cn_name": "技术专家",
        "role_ability": "巧手匠心",
        "description": "维修、改造与发明高手，对机械、义体与电子门锁了如指掌。",
        "attributes": {
            "INT": 7, "REF": 6, "DEX": 6, "TECH": 8, "COOL": 5,
            "WILL": 6, "LUCK": 6, "MOVE": 6, "BODY": 6, "EMP": 6,
        },
        "skill_bonuses": {
            "基础科技": 4, "赛博科技": 4, "电子安防": 3, "开锁": 3,
            "急救": 2, "感知": 2, "推理": 2,
        },
        "inventory": ["中型手枪", "便携工具箱", "轻型护甲夹克", "代理人终端"],
    },
    "medtech": {
        "id": "medtech",
        "name": "Medtech",
        "cn_name": "医护兵",
        "role_ability": "急救专精",
        "description": "游走于黑诊所与火线之间的医师与义体外科专家。",
        "attributes": {
            "INT": 7, "REF": 6, "DEX": 6, "TECH": 8, "COOL": 5,
            "WILL": 7, "LUCK": 5, "MOVE": 5, "BODY": 5, "EMP": 8,
        },
        "skill_bonuses": {
            "急救": 4, "赛博科技": 4, "基础科技": 2, "推理": 2,
            "抗拒酷刑药物": 2, "人性洞察": 2, "教育": 2, "手枪": 2,
        },
        "inventory": ["轻型手枪", "医疗急救包", "轻型护甲夹克", "代理人终端"],
    },
    "media": {
        "id": "media",
        "name": "Media",
        "cn_name": "媒体人",
        "role_ability": "公信力",
        "description": "追寻真相的调查记者与爆料人，擅长查档、推理与街头套话。",
        "attributes": {
            "INT": 8, "REF": 5, "DEX": 5, "TECH": 5, "COOL": 8,
            "WILL": 6, "LUCK": 7, "MOVE": 5, "BODY": 5, "EMP": 8,
        },
        "skill_bonuses": {
            "图书馆检索": 4, "推理": 4, "街头智慧": 3, "感知": 2,
            "交谈": 2, "说服": 2, "人性洞察": 2, "隐匿": 1,
        },
        "inventory": ["袖珍手枪", "加密录音终端", "轻型护甲夹克", "代理人终端"],
    },
    "exec": {
        "id": "exec",
        "name": "Exec",
        "cn_name": "公司高管",
        "role_ability": "团队协作",
        "description": "深谙企业权谋与资源调度的代理人，靠说服、贿赂与情报网支配局势。",
        "attributes": {
            "INT": 7, "REF": 5, "DEX": 5, "TECH": 5, "COOL": 8,
            "WILL": 7, "LUCK": 7, "MOVE": 5, "BODY": 5, "EMP": 8,
        },
        "skill_bonuses": {
            "说服": 4, "贿赂": 4, "交谈": 3, "人性洞察": 3,
            "教育": 2, "表演": 2, "审讯": 2,
        },
        "inventory": ["重型手枪", "防弹西装", "企业门禁卡", "代理人终端"],
    },
    "lawman": {
        "id": "lawman",
        "name": "Lawman",
        "cn_name": "执法官",
        "role_ability": "支援呼叫",
        "description": "在崩坏秩序中维持底线的警探与执法者，兼备审讯、侦查与火力。",
        "attributes": {
            "INT": 7, "REF": 7, "DEX": 6, "TECH": 5, "COOL": 7,
            "WILL": 7, "LUCK": 5, "MOVE": 6, "BODY": 6, "EMP": 6,
        },
        "skill_bonuses": {
            "手枪": 4, "长枪": 2, "审讯": 3, "推理": 3,
            "街头智慧": 2, "感知": 2, "躲避": 2, "格斗": 2,
        },
        "inventory": ["重型手枪", "战术护甲", "手铐", "代理人终端"],
    },
    "fixer": {
        "id": "fixer",
        "name": "Fixer",
        "cn_name": "中间人",
        "role_ability": "黑市人脉",
        "description": "街头信息与交易的枢纽，能弄到别人买不到的情报、货源与门路。",
        "attributes": {
            "INT": 7, "REF": 6, "DEX": 5, "TECH": 5, "COOL": 8,
            "WILL": 6, "LUCK": 7, "MOVE": 5, "BODY": 5, "EMP": 8,
        },
        "skill_bonuses": {
            "街头智慧": 4, "贿赂": 4, "说服": 3, "交谈": 3,
            "人性洞察": 2, "本地通": 2, "手枪": 2,
        },
        "inventory": ["重型手枪", "轻型护甲夹克", "黑市暗号账本", "代理人终端"],
    },
    "nomad": {
        "id": "nomad",
        "name": "Nomad",
        "cn_name": "流浪者",
        "role_ability": "座驾改装",
        "description": "驰骋于恶土与环城高速的游牧骑手，精于驾驶、维修与长枪作战。",
        "attributes": {
            "INT": 6, "REF": 8, "DEX": 7, "TECH": 7, "COOL": 6,
            "WILL": 6, "LUCK": 5, "MOVE": 6, "BODY": 6, "EMP": 5,
        },
        "skill_bonuses": {
            "驾驶": 4, "基础科技": 3, "长枪": 3, "手枪": 2,
            "感知": 2, "躲避": 2, "街头智慧": 2, "运动": 2,
        },
        "inventory": ["猎枪", "重型手枪", "轻型护甲夹克", "车载维修工具"],
    },
    "rockerboy": {
        "id": "rockerboy",
        "name": "Rockerboy",
        "cn_name": "摇滚小子",
        "role_ability": "魅力感召",
        "description": "反叛的街头偶像与意见领袖，以表演、煽动与人气撼动大企业。",
        "attributes": {
            "INT": 6, "REF": 6, "DEX": 6, "TECH": 5, "COOL": 8,
            "WILL": 6, "LUCK": 7, "MOVE": 6, "BODY": 5, "EMP": 7,
        },
        "skill_bonuses": {
            "表演": 4, "说服": 3, "交谈": 3, "街头智慧": 3,
            "人性洞察": 2, "躲避": 2, "格斗": 1, "手枪": 2,
        },
        "inventory": ["重型手枪", "便携合成器", "皮质护甲夹克", "代理人终端"],
    },
}


def _template_skills(skill_bonuses: Dict[str, int]) -> Dict[str, int]:
    """基于基础技能底值 2 构建完整模板技能表。"""
    skills = {sk: (2 if sk in _BASIC_SKILLS else 0) for sk in _SKILL_STAT}
    for sk, bonus in skill_bonuses.items():
        if sk in skills:
            skills[sk] = min(6, skills[sk] + int(bonus))
    return skills


def list_cpred_role_templates() -> List[Dict[str, Any]]:
    """返回全部 10 个赛博朋克 RED 职业建卡模板摘要。"""
    items: List[Dict[str, Any]] = []
    for tpl in CPRED_ROLE_TEMPLATES.values():
        skills = _template_skills(tpl["skill_bonuses"])
        items.append(
            {
                "id": tpl["id"],
                "name": tpl["name"],
                "cn_name": tpl["cn_name"],
                "role_ability": tpl["role_ability"],
                "description": tpl["description"],
                "attributes": dict(tpl["attributes"]),
                "skills": skills,
                "attr_total": sum(tpl["attributes"].values()),
                "skill_total": sum(skills.values()),
            }
        )
    return items


def build_cpred_role_sheet(name: str, role_id: str) -> CharacterSheet:
    """按指定职业模板生成符合 62 点属性与 42 点精简技能预算的角色表。"""
    key = (role_id or "").strip().lower()
    if key not in CPRED_ROLE_TEMPLATES:
        raise ValueError(f"未知 RED 职业模板：{role_id}")
    tpl = CPRED_ROLE_TEMPLATES[key]
    attrs = dict(tpl["attributes"])
    skills = _template_skills(tpl["skill_bonuses"])
    hp = 10 + 5 * math.ceil((attrs["BODY"] + attrs["WILL"]) / 2)
    hum = attrs["EMP"] * 10
    rs = CyberpunkRedRuleset()
    return CharacterSheet(
        name=(name or "").strip() or tpl["cn_name"],
        ruleset="cpred",
        attributes=attrs,
        skills=skills,
        resources={
            "HP": Resource(current=hp, max=hp),
            "HUM": Resource(current=hum, max=hum),
            "LUCK": Resource(current=attrs["LUCK"], max=attrs["LUCK"]),
        },
        derived=rs._build_derived(hp, attrs["BODY"]),
        inventory=list(tpl.get("inventory") or []),
        notes=f"职业：{tpl['cn_name']}（{tpl['name']}）｜专属能力：{tpl['role_ability']}",
    )


def validate_cpred_sheet_budget(
    sheet: CharacterSheet,
    ruleset_mode: str = "lite",
) -> Dict[str, Any]:
    """校验赛博朋克 RED 角色表属性与技能预算（支持 lite=42 / standard=86）。"""
    mode = "standard" if (ruleset_mode or "").strip().lower() == "standard" else "lite"
    attr_budget = 62
    skill_budget_max = 86 if mode == "standard" else 42

    issues: List[str] = []
    warnings: List[str] = []

    # 1. 属性校验
    attr_total = 0
    for stat in _STATS:
        if stat not in sheet.attributes:
            issues.append(f"缺少属性 {stat}")
            continue
        val = int(sheet.attributes[stat])
        attr_total += val
        if val < 2 or val > 8:
            issues.append(f"属性 {stat}={val} 超出允许范围 [2, 8]")
    extra_attrs = [k for k in sheet.attributes if k not in _STATS]
    if extra_attrs:
        warnings.append(f"存在非标准属性键：{'、'.join(extra_attrs)}")
    if attr_total != attr_budget:
        issues.append(f"属性总和为 {attr_total}，应恰好为 {attr_budget}")

    # 2. 技能校验
    skill_total = 0
    for sk, raw_val in sheet.skills.items():
        val = int(raw_val)
        skill_total += val
        if val < 0 or val > 6:
            issues.append(f"技能「{sk}」={val} 超出建卡范围 [0, 6]")
        if sk not in _SKILL_STAT:
            warnings.append(f"存在非标准技能「{sk}」")
    for bsk in _BASIC_SKILLS:
        if int(sheet.skills.get(bsk, 0)) < 2:
            issues.append(f"基础技能「{bsk}」不能低于 2 级")

    if skill_total > skill_budget_max:
        issues.append(f"技能总点数 {skill_total} 超过 {mode} 模式上限 {skill_budget_max}")
    elif skill_total < skill_budget_max:
        warnings.append(f"技能点尚余 {skill_budget_max - skill_total} 点未分配（{skill_total}/{skill_budget_max}）")

    return {
        "valid": len(issues) == 0,
        "mode": mode,
        "attr_total": attr_total,
        "attr_budget": attr_budget,
        "skill_total": skill_total,
        "skill_budget_max": skill_budget_max,
        "issues": issues,
        "warnings": warnings,
    }
