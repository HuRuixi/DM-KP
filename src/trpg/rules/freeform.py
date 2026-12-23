"""自由跑团规则集：无繁琐属性表，以轻量 d20 + modifier vs DC 裁定风险行动。"""

import random
from typing import Optional

from ..dice import roll, roll_keep_highest, roll_keep_lowest
from ..models import CharacterSheet, CheckRequest, CheckResult, Resource, SheetChange
from .base import Ruleset, apply_generic_change


class FreeformRuleset(Ruleset):
    """自由跑团（主持人叙事驱动）。"""

    id = "freeform"
    name = "自由跑团"
    gm_title = "主持人"
    description = "轻量叙事优先：无需复杂建卡，关键时刻以 d20 + 修正 vs DC（默认 12）裁定成败。"

    def default_sheet(self, name: str) -> CharacterSheet:
        return CharacterSheet(
            name=name,
            ruleset=self.id,
            resources={"HP": Resource(current=10, max=10)},
        )

    def random_sheet(self, name: str, rng: Optional[random.Random] = None) -> CharacterSheet:
        return self.default_sheet(name)

    def resolve(
        self,
        req: CheckRequest,
        sheet: Optional[CharacterSheet],
        rng: Optional[random.Random] = None,
    ) -> CheckResult:
        rng = rng or random.Random()

        if req.kind == "damage":
            expr = req.dice or "1d6"
            base, detail = roll(expr, rng=rng)
            total = max(0, base + req.modifier)
            return CheckResult(
                request=req,
                rolls=[base],
                total=total,
                target_value=None,
                outcome="success",
                success=True,
                detail=f"{req.actor} 伤害掷骰：{detail}",
            )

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

        dc = req.dc if req.dc is not None else 12
        total = d20 + req.modifier
        if d20 == 20:
            outcome, success, label = "critical", True, "大成功"
        elif d20 == 1:
            outcome, success, label = "fumble", False, "大失败"
        elif total >= dc:
            outcome, success, label = "success", True, "成功"
        else:
            outcome, success, label = "failure", False, "失败"

        target_name = req.target or "行动"
        mod_str = f"{req.modifier:+d}" if req.modifier else ""
        return CheckResult(
            request=req,
            rolls=all_rolls,
            total=total,
            target_value=dc,
            outcome=outcome,
            success=success,
            detail=f"{req.actor} {target_name}（DC {dc}）：{roll_desc}{mod_str}={total} → {label}",
        )

    def is_open_skill_system(self) -> bool:
        """自由跑团允许按叙事动态创建任意技能名。"""
        return True

    def apply_change(
        self,
        sheet: CharacterSheet,
        change: SheetChange,
        rng: Optional[random.Random] = None,
    ) -> str:
        desc, res_key, _ = apply_generic_change(sheet, change, rng=rng, allow_new_skill=True)
        if not desc:
            return ""
        notes = [desc]
        if res_key == "HP" and sheet.resources["HP"].current == 0:
            if "倒下" not in sheet.conditions:
                sheet.conditions.append("倒下")
                notes.append("HP 归零，附加状态「倒下」")
        return "；".join(notes)

    def prompt_rules(self) -> str:
        return (
            "规则集：自由跑团。以叙事体验为主；仅当行动结果存在不确定且失败有戏剧后果时，"
            "在 check_requests 中发起检定（默认 d20 + modifier vs dc，dc 默认 12）。"
        )

    def sheet_summary(self, sheet: CharacterSheet) -> str:
        parts = [f"{k} {v.current}/{v.max}" for k, v in sheet.resources.items()]
        line = f"{sheet.name}" + (f"｜{' '.join(parts)}" if parts else "")
        if sheet.conditions:
            line += f"｜状态：{'、'.join(sheet.conditions)}"
        if sheet.inventory:
            line += f"｜物品：{'、'.join(sheet.inventory[:10])}"
        return line
