"""状态变更与检定校验器（防虚空技能、防非法状态污染）。"""

from typing import Optional

from writing_assistant.adversary import find_matching_clock

from ..dice import eval_value_expr, roll
from ..models import (
    CharacterSheet,
    CheckRequest,
    SceneInfo,
    SessionPatch,
    SessionState,
    SheetChange,
    StatePatch,
)
from ..rules import get_ruleset
from ..rules.base import _find_key_case_insensitive
from .interfaces import (
    ParsedPlayerInput,
    StateChangeValidator,
    ValidationIssue,
    ValidationReport,
)

# 任何规则集都允许通过 sheet_changes 变更的通用非技能字段
_META_STAT_KEYS = {
    "condition", "conditions", "状态",
    "inventory", "item", "items", "物品", "道具",
}


class DefaultStateChangeValidator(StateChangeValidator):
    """基于规则集规范词表的状态变更与检定校验器。"""

    upgrade_hint = "当前为规则集白名单与表达式校验；可叠加写作引擎符号逻辑校验器验证世界观因果。"

    def _resolve_actor_name(self, state: SessionState, raw_actor: str) -> Optional[str]:
        a = (raw_actor or "").strip()
        if not a:
            return None
        pc_name = state.persona.name.strip()
        if a == pc_name or a.lower() in ("pc", "player", "玩家", "调查员"):
            return pc_name
        if state.persona.sheet and a.lower() == state.persona.sheet.name.strip().lower():
            return pc_name
        for card in state.characters:
            if card.name.strip().lower() == a.lower():
                return card.name
            for alias in card.aliases:
                if alias.strip().lower() == a.lower():
                    return card.name
        return a

    def _find_sheet(self, state: SessionState, actor_name: str) -> Optional[CharacterSheet]:
        if actor_name == state.persona.name.strip():
            return state.persona.sheet
        for card in state.characters:
            if card.name == actor_name:
                return card.sheet
        return None

    def _is_valid_dice_expr(self, expr: str) -> bool:
        try:
            roll(expr)
            return True
        except ValueError:
            return False

    def validate_patch(
        self,
        state: SessionState,
        patch: SessionPatch,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> ValidationReport:
        ruleset = get_ruleset(state.ruleset)
        is_open = ruleset.is_open_skill_system()
        report = ValidationReport()

        # -------------------- 1. 校验 check_requests --------------------
        for req in patch.check_requests:
            actor = self._resolve_actor_name(state, req.actor)
            if not actor:
                report.issues.append(
                    ValidationIssue(
                        category="check_request",
                        severity="rejected",
                        message="拦截检定请求：缺少有效执行角色名。",
                        original=req.model_dump(),
                    )
                )
                continue

            sheet = self._find_sheet(state, actor)
            updated = req.model_copy(update={"actor": actor})

            # 伤害 / 自定义骰 / 理智检定表达式合法性校验
            if updated.kind == "damage" and updated.dice and not self._is_valid_dice_expr(updated.dice):
                fallback = "1d6" if ruleset.id != "cpred" else "2d6"
                report.issues.append(
                    ValidationIssue(
                        category="check_request",
                        severity="corrected",
                        message=f"伤害骰表达式「{updated.dice}」无效，已修正为 {fallback}。",
                        original=updated.dice,
                        normalized=fallback,
                    )
                )
                updated.dice = fallback
            elif updated.kind == "sanity" and updated.dice:
                if "/" in updated.dice:
                    parts = updated.dice.split("/", 1)
                    ok_a = parts[0].strip().isdigit() or self._is_valid_dice_expr(parts[0].strip())
                    ok_b = parts[1].strip().isdigit() or self._is_valid_dice_expr(parts[1].strip())
                    if not (ok_a and ok_b):
                        report.issues.append(
                            ValidationIssue(
                                category="check_request",
                                severity="corrected",
                                message=f"理智损失表达式「{updated.dice}」无效，已修正为 0/1d3。",
                                original=updated.dice,
                                normalized="0/1d3",
                            )
                        )
                        updated.dice = "0/1d3"
                elif not updated.dice.strip().isdigit() and not self._is_valid_dice_expr(updated.dice):
                    fallback = "2d6" if ruleset.id == "cpred" else "1d3"
                    report.issues.append(
                        ValidationIssue(
                            category="check_request",
                            severity="corrected",
                            message=f"理智/人性损失表达式「{updated.dice}」无效，已修正为 {fallback}。",
                            original=updated.dice,
                            normalized=fallback,
                        )
                    )
                    updated.dice = fallback

            # 封闭技能规则集：严防虚空技能进入 pending_checks 或骰子引擎
            if not is_open and updated.kind in ("skill", "attribute", "save", "attack"):
                target = (updated.target or "").strip()
                if updated.kind == "skill":
                    if not target:
                        report.issues.append(
                            ValidationIssue(
                                category="check_request",
                                severity="rejected",
                                message=f"拦截虚空技能检定：{actor} 未指定技能名称。",
                                original=req.model_dump(),
                            )
                        )
                        continue
                    canon_sk, match_kind = ruleset.resolve_canonical_skill(target, sheet)
                    if canon_sk is not None:
                        if match_kind in ("alias", "fuzzy"):
                            report.issues.append(
                                ValidationIssue(
                                    category="check_request",
                                    severity="corrected",
                                    message=f"已将不存在的技能「{target}」自动映射为 {ruleset.name} 标准技能「{canon_sk}」。",
                                    original=target,
                                    normalized=canon_sk,
                                )
                            )
                        updated.target = canon_sk
                    else:
                        # 尝试回退为属性检定
                        canon_attr, _ = ruleset.resolve_canonical_attribute(target, sheet)
                        if canon_attr is not None:
                            report.issues.append(
                                ValidationIssue(
                                    category="check_request",
                                    severity="corrected",
                                    message=f"「{target}」不是技能名，已自动转为属性检定「{canon_attr}」。",
                                    original=target,
                                    normalized=canon_attr,
                                )
                            )
                            updated.kind = "attribute"
                            updated.target = canon_attr
                        else:
                            report.issues.append(
                                ValidationIssue(
                                    category="check_request",
                                    severity="rejected",
                                    message=f"拦截虚空技能检定：{actor} 的「{target}」不在 {ruleset.name} 可用技能列表中。",
                                    original=req.model_dump(),
                                )
                            )
                            continue

                elif updated.kind in ("attribute", "save"):
                    # 特殊放行死亡豁免
                    if updated.kind == "save" and target and ("死亡" in target or "death" in target.lower()):
                        pass
                    elif target:
                        canon_attr, a_kind = ruleset.resolve_canonical_attribute(target, sheet)
                        if canon_attr is not None:
                            if a_kind == "alias":
                                report.issues.append(
                                    ValidationIssue(
                                        category="check_request",
                                        severity="corrected",
                                        message=f"已将属性「{target}」规范化为「{canon_attr}」。",
                                        original=target,
                                        normalized=canon_attr,
                                    )
                                )
                            updated.target = canon_attr
                        else:
                            report.issues.append(
                                ValidationIssue(
                                    category="check_request",
                                    severity="rejected",
                                    message=f"拦截无效{updated.kind}检定：「{target}」不是 {ruleset.name} 合法属性。",
                                    original=req.model_dump(),
                                )
                            )
                            continue

            report.valid_checks.append(updated)

        # -------------------- 2. 校验 sheet_changes --------------------
        for change in patch.sheet_changes:
            actor = self._resolve_actor_name(state, change.actor)
            if not actor:
                report.issues.append(
                    ValidationIssue(
                        category="sheet_change",
                        severity="rejected",
                        message="拦截角色表变更：缺少有效角色名。",
                        original=change.model_dump(),
                    )
                )
                continue
            sheet = self._find_sheet(state, actor)
            if sheet is None:
                report.issues.append(
                    ValidationIssue(
                        category="sheet_change",
                        severity="rejected",
                        message=f"拦截角色表变更：未找到角色「{actor}」的数值表。",
                        original=change.model_dump(),
                    )
                )
                continue

            stat = (change.stat or "").strip()
            if not stat:
                continue
            updated_change = change.model_copy(update={"actor": actor})

            # 通用状态/物品字段直接放行
            if stat.lower() in _META_STAT_KEYS:
                report.valid_sheet_changes.append(updated_change)
                continue

            # 数值表达式校验
            try:
                eval_value_expr(str(change.value).strip())
            except ValueError:
                report.issues.append(
                    ValidationIssue(
                        category="sheet_change",
                        severity="rejected",
                        message=f"拦截非法角色表数值变更：{actor}.{stat}={change.value}（无法解析为整数或骰子式）。",
                        original=change.model_dump(),
                    )
                )
                continue

            # 资源 / 属性 / 衍生 / 已有技能精确命中
            if (
                _find_key_case_insensitive(sheet.resources, stat) is not None
                or _find_key_case_insensitive(sheet.attributes, stat) is not None
                or _find_key_case_insensitive(sheet.derived, stat) is not None
                or _find_key_case_insensitive(sheet.skills, stat) is not None
            ):
                report.valid_sheet_changes.append(updated_change)
                continue

            # 开放技能系统允许新建技能
            if is_open:
                report.valid_sheet_changes.append(updated_change)
                continue

            # 封闭技能系统：尝试别名映射，失败则拒绝虚空造技能
            canon_attr, _ = ruleset.resolve_canonical_attribute(stat, sheet)
            if canon_attr is not None and _find_key_case_insensitive(sheet.attributes, canon_attr) is not None:
                updated_change.stat = canon_attr
                report.issues.append(
                    ValidationIssue(
                        category="sheet_change",
                        severity="corrected",
                        message=f"已将角色表属性变更「{stat}」规范化为「{canon_attr}」。",
                        original=stat,
                        normalized=canon_attr,
                    )
                )
                report.valid_sheet_changes.append(updated_change)
                continue

            canon_sk, _ = ruleset.resolve_canonical_skill(stat, sheet)
            if canon_sk is not None and _find_key_case_insensitive(sheet.skills, canon_sk) is not None:
                updated_change.stat = canon_sk
                report.issues.append(
                    ValidationIssue(
                        category="sheet_change",
                        severity="corrected",
                        message=f"已将不存在的技能变更「{stat}」自动映射为「{canon_sk}」。",
                        original=stat,
                        normalized=canon_sk,
                    )
                )
                report.valid_sheet_changes.append(updated_change)
                continue

            report.issues.append(
                ValidationIssue(
                    category="sheet_change",
                    severity="rejected",
                    message=f"拦截虚空技能/属性变更：禁止为「{actor}」凭空创建不存在的字段「{stat}」。",
                    original=change.model_dump(),
                )
            )

        # -------------------- 3. 校验 state_changes --------------------
        known_actors = {state.persona.name.strip()} | {c.name.strip() for c in state.characters}
        for sp in patch.state_changes:
            target = (sp.target or "").strip()
            field = (sp.field or "").strip()
            if not target or not field:
                continue
            if target.startswith("_") or field.startswith("_"):
                report.issues.append(
                    ValidationIssue(
                        category="state_change",
                        severity="rejected",
                        message=f"拦截内部保留字段写入：{target}.{field}。",
                        original=sp.model_dump(),
                    )
                )
                continue
            if field == "status" and "死亡" in str(sp.value) and target not in known_actors:
                report.issues.append(
                    ValidationIssue(
                        category="state_change",
                        severity="warning",
                        message=f"状态提醒：试图将非在场角色「{target}」标记为「{sp.value}」。",
                        original=sp.model_dump(),
                    )
                )
            report.valid_state_changes.append(sp)

        # -------------------- 4. 校验 adversary_updates（严防虚空造新反派时钟） --------------------
        is_correction = parsed_input is not None and parsed_input.intent in ("correction", "ooc")
        for upd in patch.adversary_updates:
            matched = find_matching_clock(state.adversary_clocks, upd.name)
            if matched is None:
                report.issues.append(
                    ValidationIssue(
                        category="adversary_update",
                        severity="rejected",
                        message=f"拦截虚空势力时钟更新：「{upd.name}」未在当前会话登记。",
                        original=upd.model_dump(),
                    )
                )
                continue
            norm_upd = upd.model_copy(update={"name": matched.name})
            # 常规回合限制单步幅度防暴走；OOC 修正回合放宽回退范围顺从玩家纠偏
            if is_correction:
                p_lo, p_hi = -12, 12
                a_lo, a_hi = -1.0, 1.0
            else:
                p_lo, p_hi = -2, 1
                a_lo, a_hi = -0.3, 0.25
            if norm_upd.progress_delta < p_lo or norm_upd.progress_delta > p_hi:
                clamped_p = max(p_lo, min(p_hi, norm_upd.progress_delta))
                report.issues.append(
                    ValidationIssue(
                        category="adversary_update",
                        severity="corrected",
                        message=f"势力时钟「{matched.name}」单轮进度变化 {norm_upd.progress_delta:+d} 超出安全幅度，已限制为 {clamped_p:+d}。",
                        original=norm_upd.progress_delta,
                        normalized=clamped_p,
                    )
                )
                norm_upd.progress_delta = clamped_p
            if norm_upd.alertness_delta < a_lo or norm_upd.alertness_delta > a_hi:
                clamped_a = round(max(a_lo, min(a_hi, norm_upd.alertness_delta)), 3)
                report.issues.append(
                    ValidationIssue(
                        category="adversary_update",
                        severity="corrected",
                        message=f"势力时钟「{matched.name}」单轮警觉变化 {norm_upd.alertness_delta:+.2f} 超出安全幅度，已限制为 {clamped_a:+.2f}。",
                        original=norm_upd.alertness_delta,
                        normalized=clamped_a,
                    )
                )
                norm_upd.alertness_delta = clamped_a
            report.valid_adversary_updates.append(norm_upd)

        # -------------------- 5. 校验 scene --------------------
        if patch.scene is not None:
            loc = (patch.scene.location or "").strip()
            tm = (patch.scene.time or "").strip()
            mood = (patch.scene.mood or "").strip()
            if loc or tm or mood:
                report.valid_scene = SceneInfo(location=loc, time=tm, mood=mood)

        return report
