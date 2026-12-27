"""状态变更与检定校验器（防虚空技能、只读 OOC 保护、状态冲突检测与武器技能解析）。"""

from copy import deepcopy
from typing import Optional

from ..assets import apply_asset_updates, resolve_update
from ..state_policy import is_inventory_stat, tracked_keys, variable_error, write_variable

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
}

# 状态值极性翻转对（用于 DEF-002 状态冲突高亮告警）
_POLARITY_PAIRS = (
    ("有", "无"),
    ("是", "否"),
    ("存活", "死亡"),
    ("完好", "损毁"),
    ("完好", "报废"),
    ("完好", "损坏"),
    ("完好", "丢失"),
    ("正常", "损坏"),
    ("在", "不在"),
    ("在场", "不在场"),
    ("开", "关"),
    ("开启", "关闭"),
    ("安全", "危险"),
    ("未暴露", "已暴露"),
)

# 当规则集尚未提供 resolve_weapon_skill 时的轻量回退映射
_FALLBACK_WEAPON_SKILL_ALIASES = {
    "步枪": "长枪",
    "突击步枪": "长枪",
    "狙击步枪": "长枪",
    "霰弹枪": "长枪",
    "散弹枪": "长枪",
    "冲锋枪": "长枪",
    "机枪": "长枪",
    "手枪": "手枪",
    "左轮": "手枪",
    "左轮手枪": "手枪",
    "自动手枪": "手枪",
    "重型手枪": "手枪",
    "匕首": "格斗",
    "小刀": "格斗",
    "短刀": "格斗",
    "太刀": "格斗",
    "刀": "格斗",
    "剑": "格斗",
    "拳击": "格斗",
    "徒手": "格斗",
    "弓": "弓术",
    "弩": "弓术",
}

_SHARP_ASSET_STATUS_SETS = (
    {"完好", "正常", "可用", "良好"},
    {"报废", "损毁", "损坏", "销毁", "丢失", "遗失", "被毁"},
)


def _is_polarity_flip(old_val: str, new_val: str) -> bool:
    o = (old_val or "").strip()
    n = (new_val or "").strip()
    if not o or not n or o == n:
        return False
    for a, b in _POLARITY_PAIRS:
        if (a in o and b in n and a not in n) or (b in o and a in n and b not in n):
            return True
    return False


def _is_sharp_asset_flip(old_status: str, new_status: str) -> bool:
    o = (old_status or "").strip()
    n = (new_status or "").strip()
    if not o or not n or o == n:
        return False
    g0, g1 = _SHARP_ASSET_STATUS_SETS
    o_good = any(k in o for k in g0)
    o_bad = any(k in o for k in g1)
    n_good = any(k in n for k in g0)
    n_bad = any(k in n for k in g1)
    return (o_good and n_bad) or (o_bad and n_good)


def _infer_skill_from_reason(ruleset, sheet: Optional[CharacterSheet], reason: str) -> Optional[str]:
    """当技能名无效时，尝试从检定原因说明中反推合法标准技能名（DEF-004）。"""
    text = (reason or "").strip()
    if not text:
        return None
    text_l = text.lower()
    valid_skills = ruleset.valid_skills(sheet)
    if not valid_skills:
        return None
    valid_lower = {v.lower(): v for v in valid_skills}

    for sk in sorted(valid_skills, key=len, reverse=True):
        if len(sk) >= 2 and sk.lower() in text_l:
            return sk

    aliases = ruleset.skill_aliases() or {}
    for alias_k in sorted(aliases.keys(), key=len, reverse=True):
        if len(alias_k) >= 2 and alias_k.lower() in text_l:
            canon = aliases[alias_k]
            mapped = valid_lower.get(str(canon).lower())
            if mapped is not None:
                return mapped
    return None


def _matches_weapon_asset(state: SessionState, target: str) -> bool:
    t = (target or "").strip().lower()
    if not t:
        return False
    for asset in state.assets:
        if asset.asset_id and asset.asset_id.lower() == t:
            return True
        if asset.name and (asset.name.lower() == t or t in asset.name.lower() or asset.name.lower() in t):
            return True
        if any(a.strip().lower() == t for a in asset.aliases if a):
            return True
    return False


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

    def _resolve_weapon_skill(self, ruleset, target: str, sheet: Optional[CharacterSheet]) -> Optional[str]:
        fn = getattr(ruleset, "resolve_weapon_skill", None)
        if callable(fn):
            res = fn(target, sheet)
            if isinstance(res, tuple):
                return res[0]
            if res:
                return str(res)
        # 轻量回退：按常见武器名映射到标准技能
        cleaned = (target or "").strip()
        for wk, sk_name in _FALLBACK_WEAPON_SKILL_ALIASES.items():
            if wk in cleaned:
                canon, _ = ruleset.resolve_canonical_skill(sk_name, sheet)
                if canon is not None:
                    return canon
        canon_direct, _ = ruleset.resolve_canonical_skill(cleaned, sheet)
        return canon_direct

    def validate_patch(
        self,
        state: SessionState,
        patch: SessionPatch,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> ValidationReport:
        ruleset = get_ruleset(state.ruleset)
        is_open = ruleset.is_open_skill_system()
        report = ValidationReport()

        # -------------------- 0. 只读 OOC 查询保护（DEF-003） --------------------
        if parsed_input is not None and parsed_input.preserve_world_state:
            dropped = []
            if patch.check_requests:
                dropped.append(f"{len(patch.check_requests)} 项检定")
            if patch.sheet_changes:
                dropped.append(f"{len(patch.sheet_changes)} 项角色表变更")
            if patch.state_changes:
                dropped.append(f"{len(patch.state_changes)} 项世界状态变更")
            if patch.adversary_updates:
                dropped.append(f"{len(patch.adversary_updates)} 项势力时钟更新")
            if patch.asset_updates:
                dropped.append(f"{len(patch.asset_updates)} 项资产变更")
            if patch.scene is not None:
                dropped.append("场景更新")
            if dropped:
                report.issues.append(
                    ValidationIssue(
                        category="state_change",
                        severity="warning",
                        message=f"只读 OOC 查询保护：已拦截全部世界变更（{'、'.join(dropped)}），保持零状态修改。",
                        original=dropped,
                    )
                )
            return report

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
                report.rejected_checks.append(req)
                continue

            sheet = self._find_sheet(state, actor)
            updated = req.model_copy(update={"actor": actor})
            if updated.kind == 'attack' and state.catalog:
                for item in state.assets:
                    template = state.catalog.get(item.template_id)
                    if not template or template.category != 'weapon':
                        continue
                    if updated.target.strip() not in (item.asset_id, item.name):
                        continue
                    if (item.holder or item.owner) != actor or not item.equipped:
                        continue
                    auto = template.auto and any(x in req.reason for x in ('扫射','自动射击','连发'))
                    updated.target = '自动射击' if auto else template.skill
                    break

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
                        inferred = _infer_skill_from_reason(ruleset, sheet, updated.reason)
                        if inferred:
                            report.issues.append(
                                ValidationIssue(
                                    category="check_request",
                                    severity="corrected",
                                    message=f"检定未指定技能名，已根据原因推断为 {ruleset.name} 标准技能「{inferred}」。",
                                    original=target,
                                    normalized=inferred,
                                )
                            )
                            updated.target = inferred
                        else:
                            report.issues.append(
                                ValidationIssue(
                                    category="check_request",
                                    severity="rejected",
                                    message=f"拦截虚空技能检定：{actor} 未指定技能名称。",
                                    original=req.model_dump(),
                                )
                            )
                            report.rejected_checks.append(updated)
                            continue
                    else:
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
                            # 尝试从 reason 推断合法技能
                            inferred = _infer_skill_from_reason(ruleset, sheet, updated.reason)
                            if inferred is not None:
                                report.issues.append(
                                    ValidationIssue(
                                        category="check_request",
                                        severity="corrected",
                                        message=f"「{target}」不是合法技能，已根据原因推断为标准技能「{inferred}」。",
                                        original=target,
                                        normalized=inferred,
                                    )
                                )
                                updated.target = inferred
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
                                    report.rejected_checks.append(updated)
                                    continue

                elif updated.kind == "attack":
                    if target:
                        canon_attr, a_kind = ruleset.resolve_canonical_attribute(target, sheet)
                        if canon_attr is not None:
                            if a_kind == "alias":
                                report.issues.append(
                                    ValidationIssue(
                                        category="check_request",
                                        severity="corrected",
                                        message=f"已将攻击检定属性「{target}」规范化为「{canon_attr}」。",
                                        original=target,
                                        normalized=canon_attr,
                                    )
                                )
                            updated.target = canon_attr
                        else:
                            weapon_skill = self._resolve_weapon_skill(ruleset, target, sheet)
                            if weapon_skill is not None:
                                if weapon_skill != target:
                                    report.issues.append(
                                        ValidationIssue(
                                            category="check_request",
                                            severity="corrected",
                                            message=f"攻击目标「{target}」已关联 {ruleset.name} 武器技能「{weapon_skill}」。",
                                            original=target,
                                            normalized=weapon_skill,
                                        )
                                    )
                                    # 若命中具体武器资产或属于已知武器名，保留原 target 以便 ENH-002 精确匹配资产加成
                                    if not (
                                        _matches_weapon_asset(state, target)
                                        or any(wk in target for wk in _FALLBACK_WEAPON_SKILL_ALIASES)
                                    ):
                                        updated.target = weapon_skill
                            else:
                                report.issues.append(
                                    ValidationIssue(
                                        category="check_request",
                                        severity="rejected",
                                        message=f"拦截无效攻击检定：「{target}」未匹配 {ruleset.name} 的武器技能或合法属性。",
                                        original=req.model_dump(),
                                    )
                                )
                                report.rejected_checks.append(updated)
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
                            report.rejected_checks.append(updated)
                            continue

            report.valid_checks.append(updated)

        if report.rejected_checks and not report.valid_checks:
            report.needs_check_readjudication = True

        # 先在影子台账上按提交顺序检查，捕获同一轮形成的容器循环。
        shadow = state
        names = tracked_keys(state)
        if patch.asset_updates:
            shadow = state.model_copy(update={"assets": deepcopy(state.assets),
                                              "characters": deepcopy(state.characters)})
            for upd in patch.asset_updates:
                try:
                    if upd.modifiers is not None or upd.effect_key is not None:
                        raise ValueError("数值修正与效果键只能由人工或规则系统维护")
                    if upd.asset_id and not any(
                            a.asset_id.casefold() == upd.asset_id.strip().casefold() for a in state.assets):
                        raise ValueError("请先取得已提交的资产编号")
                    existing = resolve_update(shadow, upd)
                    if not upd.reason.strip() or upd.reason.strip() == "剧情变化":
                        raise ValueError("请说明具体事件依据")
                    if existing and upd.status and _is_sharp_asset_flip(existing.status, upd.status):
                        report.issues.append(ValidationIssue(category="asset_update", severity="warning",
                            message=f"资产状态剧变提醒：{existing.asset_id} {existing.status} → {upd.status}（{upd.reason}）"))
                    if parsed_input and parsed_input.segments:
                        from ..asset_identity import owner_binding
                        def independent(label):
                            return bool(label and owner_binding(state,label)[1].startswith("npc:"))
                        if independent(upd.owner) or independent(upd.holder):
                            raise ValueError("同伴须自行接收资产，不能由旁白代领")
                        if existing and (existing.holder_ref or existing.owner_ref).startswith('npc:') and any(
                            field is not None for field in [upd.holder,upd.owner,upd.equipped,upd.location]):
                            raise ValueError("禁止由旁白操作同伴持有的物品")
                    apply_asset_updates(shadow, [upd], current_round=state.round)
                    report.valid_asset_updates.append(upd)
                except ValueError as exc:
                    report.issues.append(ValidationIssue(category="asset_update", severity="rejected",
                        message=f"拒绝资产变更「{upd.asset_id or upd.name}」：{exc}", original=upd.model_dump()))
            names = tracked_keys(shadow)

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

            if is_inventory_stat(stat):
                report.issues.append(ValidationIssue(category="sheet_change", severity="rejected",
                    message="实物变更请用 asset_updates", original=change.model_dump()))
                continue
            # 通用状态字段直接放行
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

        # -------------------- 3. 校验 state_changes（含 DEF-002 冲突检测与审计） --------------------
        is_correction = parsed_input is not None and parsed_input.intent in ("correction", "ooc")
        known_actors = {state.persona.name.strip()} | {c.name.strip() for c in state.characters}
        pending = deepcopy(state.variables) if patch.state_changes else {}
        for sp in patch.state_changes:
            target = (sp.target or "").strip()
            field = (sp.field or "").strip()
            if not target or not field:
                continue
            sp = sp.model_copy(update={"field": field, "target": target})
            error = variable_error(pending, sp, names)
            if error:
                report.issues.append(ValidationIssue(category="state_change", severity="rejected",
                    message=f"拦截 {target}.{field}：{error}", original=sp.model_dump()))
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

            group = pending if field == "variable" else pending.get(field, {})
            old = group.get(target)
            if old is not None and str(old) != sp.value and not is_correction:
                flip = _is_polarity_flip(str(old), sp.value)
                prefix = "状态冲突" if flip else "状态覆盖提醒"
                report.issues.append(ValidationIssue(category="state_change", severity="warning",
                    message=f"{prefix}：「{target}」的 {field} 原值「{old}」，提议「{sp.value}」。",
                    original=old, normalized=sp.value))
                if (flip or field == "variable") and sp.reason.strip() in ("", "剧情变化"):
                    report.issues.append(ValidationIssue(category="state_change", severity="rejected",
                        message=f"保留「{target}」原值，缺少变更原因。", original=sp.model_dump()))
                    continue
            write_variable(pending, sp, state.round, audit=False)
            report.valid_state_changes.append(sp)

        # -------------------- 4. 校验 adversary_updates（严防虚空造新反派时钟） --------------------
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


        # -------------------- 6. 校验 scene --------------------
        if patch.scene is not None:
            loc = (patch.scene.location or "").strip()
            tm = (patch.scene.time or "").strip()
            mood = (patch.scene.mood or "").strip()
            if loc or tm or mood:
                report.valid_scene = SceneInfo(location=loc, time=tm, mood=mood)

        return report
