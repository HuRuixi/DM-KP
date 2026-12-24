"""重要资产台账与装备修正计算内核（ENH-001 / ENH-002）。

职责：
1. 为重要资产分配全局唯一递增编号（AST-0001 等）。
2. 按编号、精确名称或别名（大小写不敏感）查找资产。
3. 登记或增量更新资产，为每个发生变化的字段追加 AssetChangeRecord 审计记录。
4. 为 DM prompt / 公开视图生成紧凑资产摘要。
5. 根据归属、状态、物理位置、检定相关性与 effect_key 去重规则计算装备检定修正。
"""

from typing import Any, Dict, List, Optional, Tuple

from .models import AssetChangeRecord, AssetUpdate, CharacterSheet, CheckRequest, TrackedAsset

# 不可用状态关键词（命中任一即视为当前无法提供装备加成）
UNAVAILABLE_STATUS_KEYWORDS: Tuple[str, ...] = (
    "损坏",
    "报废",
    "损毁",
    "丢失",
    "销毁",
    "遗失",
    "寄放",
    "封存",
)

# 默认随身位置标记
PORTABLE_LOCATIONS: Tuple[str, ...] = ("", "随身", "装备", "已装备", "身上", "手持")


# -------------------- 唯一编号与查找 --------------------


def allocate_asset_id(state: Any) -> str:
    """递增 state.asset_seq 并分配形如 AST-0001 的唯一资产编号。"""
    existing_ids = {
        (getattr(a, "asset_id", "") or "").strip().upper()
        for a in (getattr(state, "assets", None) or [])
    }
    seq = int(getattr(state, "asset_seq", 0) or 0)
    while True:
        seq += 1
        candidate = f"AST-{seq:04d}"
        if candidate not in existing_ids:
            state.asset_seq = seq
            return candidate


def find_asset(
    state: Any,
    *,
    asset_id: str = "",
    name: str = "",
) -> Optional[TrackedAsset]:
    """按编号、精确名称或别名（大小写不敏感）查找已登记资产。"""
    assets: List[TrackedAsset] = list(getattr(state, "assets", None) or [])
    aid = (asset_id or "").strip().lower()
    nm = (name or "").strip().lower()

    if aid:
        for asset in assets:
            if (asset.asset_id or "").strip().lower() == aid:
                return asset

    if nm:
        # 优先精确匹配名称
        for asset in assets:
            if (asset.name or "").strip().lower() == nm:
                return asset
        # 其次匹配别名
        for asset in assets:
            for alias in asset.aliases or []:
                if (alias or "").strip().lower() == nm:
                    return asset

    return None


# -------------------- 登记与审计更新 --------------------


def _serialize_modifiers(mods: Optional[Dict[str, int]]) -> str:
    """将修正字典序列化为易读审计文本。"""
    if not mods:
        return "无"
    return ", ".join(f"{k}:{v:+d}" for k, v in sorted(mods.items()))


def register_asset(
    state: Any,
    name: str,
    category: str = "item",
    owner: str = "",
    location: str = "随身",
    status: str = "完好",
    equipped: bool = False,
    aliases: Optional[List[str]] = None,
    applicable_skills: Optional[List[str]] = None,
    modifiers: Optional[Dict[str, int]] = None,
    effect_key: str = "",
    notes: str = "",
    current_round: int = 0,
    reason: str = "登记入册",
) -> TrackedAsset:
    """登记一项新重要资产并分配唯一 AST-xxxx 编号。"""
    asset_id = allocate_asset_id(state)
    clean_name = (name or "").strip() or asset_id
    clean_owner = (owner or "").strip()
    clean_loc = (location or "").strip() or "随身"
    clean_status = (status or "").strip() or "完好"
    clean_mods = {str(k).strip(): int(v) for k, v in (modifiers or {}).items() if str(k).strip()}
    clean_reason = (reason or "").strip() or "登记入册"

    valid_categories = ("weapon", "armor", "tool", "cyberware", "vehicle", "item", "document")
    cat = category if category in valid_categories else "item"

    record = AssetChangeRecord(
        round=current_round,
        field="create",
        old_value="",
        new_value=(
            f"{asset_id} {clean_name}（归属:{clean_owner or '无'}｜"
            f"位置:{clean_loc}｜状态:{clean_status}｜"
            f"装备:{'是' if equipped else '否'}）"
        ),
        reason=clean_reason,
    )
    asset = TrackedAsset(
        asset_id=asset_id,
        name=clean_name,
        category=cat,  # type: ignore[arg-type]
        owner=clean_owner,
        location=clean_loc,
        status=clean_status,
        equipped=bool(equipped),
        aliases=[a.strip() for a in (aliases or []) if (a or "").strip()],
        applicable_skills=[s.strip() for s in (applicable_skills or []) if (s or "").strip()],
        modifiers=clean_mods,
        effect_key=(effect_key or "").strip(),
        notes=(notes or "").strip(),
        history=[record],
    )
    state.assets.append(asset)
    return asset


def apply_asset_updates(
    state: Any,
    updates: List[AssetUpdate],
    current_round: int = 0,
) -> List[str]:
    """批量应用 AssetUpdate：更新已有资产或登记新资产，并记录逐字段审计历史。"""
    summaries: List[str] = []
    if not updates:
        return summaries

    for upd in updates:
        aid = (upd.asset_id or "").strip()
        nm = (upd.name or "").strip()
        if not aid and not nm:
            continue
        reason = (upd.reason or "").strip() or "剧情变化"

        existing = find_asset(state, asset_id=aid, name=nm)
        if existing is None:
            new_asset = register_asset(
                state,
                name=nm or aid,
                category=upd.category,
                owner=upd.owner or "",
                location=upd.location if upd.location is not None else "随身",
                status=upd.status if upd.status is not None else "完好",
                equipped=bool(upd.equipped) if upd.equipped is not None else False,
                modifiers=dict(upd.modifiers) if upd.modifiers is not None else {},
                effect_key=upd.effect_key or "",
                current_round=current_round,
                reason=reason,
            )
            summaries.append(f"登记资产 {new_asset.asset_id}「{new_asset.name}」（{reason}）")
            continue

        field_changes: List[str] = []

        if upd.owner is not None:
            new_owner = upd.owner.strip()
            if new_owner != existing.owner:
                existing.history.append(
                    AssetChangeRecord(
                        round=current_round,
                        field="owner",
                        old_value=existing.owner,
                        new_value=new_owner,
                        reason=reason,
                    )
                )
                field_changes.append(f"归属:{existing.owner or '无'}→{new_owner or '无'}")
                existing.owner = new_owner

        if upd.location is not None:
            new_loc = upd.location.strip()
            if new_loc != existing.location:
                existing.history.append(
                    AssetChangeRecord(
                        round=current_round,
                        field="location",
                        old_value=existing.location,
                        new_value=new_loc,
                        reason=reason,
                    )
                )
                field_changes.append(f"位置:{existing.location or '无'}→{new_loc or '无'}")
                existing.location = new_loc

        if upd.status is not None:
            new_status = upd.status.strip()
            if new_status != existing.status:
                existing.history.append(
                    AssetChangeRecord(
                        round=current_round,
                        field="status",
                        old_value=existing.status,
                        new_value=new_status,
                        reason=reason,
                    )
                )
                field_changes.append(f"状态:{existing.status or '无'}→{new_status or '无'}")
                existing.status = new_status

        if upd.equipped is not None:
            new_eq = bool(upd.equipped)
            if new_eq != existing.equipped:
                existing.history.append(
                    AssetChangeRecord(
                        round=current_round,
                        field="equipped",
                        old_value="是" if existing.equipped else "否",
                        new_value="是" if new_eq else "否",
                        reason=reason,
                    )
                )
                field_changes.append(f"装备:{'是' if existing.equipped else '否'}→{'是' if new_eq else '否'}")
                existing.equipped = new_eq

        if upd.modifiers is not None:
            new_mods = {str(k).strip(): int(v) for k, v in upd.modifiers.items() if str(k).strip()}
            if new_mods != existing.modifiers:
                existing.history.append(
                    AssetChangeRecord(
                        round=current_round,
                        field="modifiers",
                        old_value=_serialize_modifiers(existing.modifiers),
                        new_value=_serialize_modifiers(new_mods),
                        reason=reason,
                    )
                )
                field_changes.append(
                    f"修正:{_serialize_modifiers(existing.modifiers)}→{_serialize_modifiers(new_mods)}"
                )
                existing.modifiers = new_mods

        if upd.effect_key is not None:
            new_ek = upd.effect_key.strip()
            if new_ek != existing.effect_key:
                existing.history.append(
                    AssetChangeRecord(
                        round=current_round,
                        field="effect_key",
                        old_value=existing.effect_key,
                        new_value=new_ek,
                        reason=reason,
                    )
                )
                field_changes.append(f"效应键:{existing.effect_key or '无'}→{new_ek or '无'}")
                existing.effect_key = new_ek

        if field_changes:
            summaries.append(
                f"更新资产 {existing.asset_id}「{existing.name}」：{'、'.join(field_changes)}（{reason}）"
            )

    return summaries


# -------------------- Prompt 摘要 --------------------


def format_assets_brief(state: Any, max_items: int = 12) -> str:
    """生成面向 DM prompt / 公开世界视图的紧凑重要资产台账摘要。"""
    assets: List[TrackedAsset] = list(getattr(state, "assets", None) or [])
    if not assets:
        return ""
    lines: List[str] = []
    for asset in assets[: max(1, max_items)]:
        parts = [f"{asset.asset_id} {asset.name}"]
        if asset.owner:
            parts.append(f"归属:{asset.owner}")
        parts.append(f"位置:{asset.location or '随身'}")
        parts.append(f"状态:{asset.status or '完好'}")
        if asset.equipped:
            parts.append("已装备")
        if asset.modifiers:
            parts.append("修正:" + _serialize_modifiers(asset.modifiers))
        lines.append("- " + "｜".join(parts))
    if len(assets) > max_items:
        lines.append(f"- ……另有 {len(assets) - max_items} 项资产")
    return "\n".join(lines)


# -------------------- 装备加成结算（ENH-002） --------------------


def _is_asset_usable(asset: TrackedAsset) -> bool:
    """判断资产当前状态是否可用（未损坏/丢失/寄放/封存）。"""
    status = (asset.status or "").strip()
    if not status:
        return True
    return not any(kw in status for kw in UNAVAILABLE_STATUS_KEYWORDS)


def _is_location_available(asset: TrackedAsset, scene_location: str) -> bool:
    """判断资产当前是否随身或在当前场景可用。"""
    loc = (asset.location or "").strip()
    if loc in PORTABLE_LOCATIONS:
        return True
    scene_loc = (scene_location or "").strip().lower()
    if not scene_loc:
        return False
    loc_lower = loc.lower()
    return scene_loc in loc_lower or loc_lower in scene_loc


def _match_name_or_alias(asset: TrackedAsset, tokens: List[str]) -> bool:
    """判断检定目标是否命中资产名称或别名。"""
    if not tokens:
        return False
    candidates = [asset.name] + list(asset.aliases or [])
    for tok in tokens:
        tok_l = tok.lower()
        for cand in candidates:
            cand_l = (cand or "").strip().lower()
            if not cand_l:
                continue
            if tok_l == cand_l:
                return True
            if len(tok_l) >= 2 and (tok_l in cand_l or (len(cand_l) >= 2 and cand_l in tok_l)):
                return True
    return False


def _match_applicable_skills(asset: TrackedAsset, tokens: List[str]) -> bool:
    """判断检定目标是否命中资产的适用技能列表。"""
    if not tokens or not asset.applicable_skills:
        return False
    skills_l = {(s or "").strip().lower() for s in asset.applicable_skills if (s or "").strip()}
    return any(tok.lower() in skills_l for tok in tokens)


def _extract_matching_modifier(
    asset: TrackedAsset,
    req: CheckRequest,
    tokens: List[str],
) -> Optional[Tuple[str, int]]:
    """从资产 modifiers 中提取适用于当前检定的 (键名, 修正值)；不相关返回 None。"""
    if not asset.modifiers:
        return None

    mods_lower = {k.strip().lower(): (k.strip(), int(v)) for k, v in asset.modifiers.items() if k.strip()}
    name_matched = _match_name_or_alias(asset, tokens)
    skill_matched = _match_applicable_skills(asset, tokens)
    kind_l = (req.kind or "").strip().lower()

    # 1. 目标词直接命中 modifier 的具体技能/武器键
    for tok in tokens:
        tok_l = tok.lower()
        if tok_l in mods_lower and tok_l not in ("all", "*"):
            key, val = mods_lower[tok_l]
            if val != 0:
                return key, val

    # 2. 命中资产名称/别名或 applicable_skills 时，允许提取 kind（如 attack/damage/skill）或 all
    if name_matched or skill_matched:
        if kind_l in mods_lower and mods_lower[kind_l][1] != 0:
            return mods_lower[kind_l]
        for any_key in ("all", "*"):
            if any_key in mods_lower and mods_lower[any_key][1] != 0:
                return mods_lower[any_key]

    # 3. 若检定未指定 target，且资产处于已装备状态，允许按 kind 生效
    if not tokens and asset.equipped:
        if kind_l in mods_lower and mods_lower[kind_l][1] != 0:
            return mods_lower[kind_l]
        for any_key in ("all", "*"):
            if any_key in mods_lower and mods_lower[any_key][1] != 0:
                return mods_lower[any_key]

    # 4. 仅当资产未声明 applicable_skills 且已装备时，通用 all/* 可对相关检定生效
    if asset.equipped and not asset.applicable_skills and kind_l != "damage":
        for any_key in ("all", "*"):
            if any_key in mods_lower and mods_lower[any_key][1] != 0:
                return mods_lower[any_key]

    return None


def compute_equipment_modifiers(
    req: CheckRequest,
    sheet: Optional[CharacterSheet],
    assets: Optional[List[TrackedAsset]] = None,
    scene_location: str = "",
    resolved_target: str = "",
) -> Tuple[int, List[Dict[str, Any]]]:
    """计算适用于本次检定的装备总修正与明细，并对相同 effect_key 去重取最高值。

    兼容说明：普通 default_sheet.inventory 字符串物品不会凭空产生加值，
    仅对显式登记且包含 modifiers 的 TrackedAsset 结算装备修正。
    """
    if not assets:
        return 0, []

    actor_name = (req.actor or (sheet.name if sheet else "") or "").strip().lower()
    tokens: List[str] = []
    for raw in (req.target, resolved_target):
        cleaned = (raw or "").strip()
        if cleaned and cleaned.lower() not in {t.lower() for t in tokens}:
            tokens.append(cleaned)

    grouped: Dict[str, List[Dict[str, Any]]] = {}

    for asset in assets:
        if not asset.modifiers:
            continue
        owner_l = (asset.owner or "").strip().lower()
        # 归属校验：仅属于当前检定角色，或无归属但该角色已装备
        if owner_l:
            if not actor_name or owner_l != actor_name:
                continue
        elif not asset.equipped:
            continue

        if not _is_asset_usable(asset):
            continue
        if not _is_location_available(asset, scene_location):
            continue

        matched = _extract_matching_modifier(asset, req, tokens)
        if matched is None:
            continue
        mod_key, mod_val = matched
        dedup_key = (asset.effect_key or "").strip().lower() or mod_key.lower()
        source = f"{asset.asset_id} {asset.name}".strip() if asset.asset_id else asset.name

        grouped.setdefault(dedup_key, []).append(
            {
                "asset_id": asset.asset_id,
                "source": source,
                "value": mod_val,
                "effect_key": dedup_key,
                "mod_key": mod_key,
            }
        )

    total_bonus = 0
    breakdown: List[Dict[str, Any]] = []

    for dedup_key, entries in grouped.items():
        # 同效应键取最高加成，其余标记为未叠加
        entries_sorted = sorted(entries, key=lambda item: item["value"], reverse=True)
        winner = entries_sorted[0]
        total_bonus += winner["value"]
        breakdown.append(
            {
                "asset_id": winner["asset_id"],
                "source": winner["source"],
                "value": winner["value"],
                "effect_key": winner["effect_key"],
                "applied": True,
                "note": f"命中「{winner['mod_key']}」",
            }
        )
        for loser in entries_sorted[1:]:
            breakdown.append(
                {
                    "asset_id": loser["asset_id"],
                    "source": loser["source"],
                    "value": loser["value"],
                    "effect_key": loser["effect_key"],
                    "applied": False,
                    "note": "与更高同类加成重复，未叠加",
                }
            )

    return total_bonus, breakdown


def format_modifier_breakdown(breakdown: List[Dict[str, Any]]) -> str:
    """将装备修正明细格式化为简洁中文后缀；无明细时返回空字符串。"""
    if not breakdown:
        return ""
    parts: List[str] = []
    for item in breakdown:
        src = item.get("source", "装备")
        val = int(item.get("value", 0))
        if item.get("applied", True):
            parts.append(f"{src}{val:+d}")
        else:
            note = item.get("note", "未叠加")
            parts.append(f"{src}{val:+d}({note})")
    return "｜装备修正：" + "、".join(parts)
