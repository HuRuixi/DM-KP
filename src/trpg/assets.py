"""重要资产台账与装备修正计算内核（ENH-001 / ENH-002）。

职责：
1. 为重要资产分配会话内唯一递增编号（AST-0001 等）。
2. 按编号、精确名称或别名（大小写不敏感）查找资产。
3. 登记或增量更新资产，为每个发生变化的字段追加 AssetChangeRecord 审计记录。
4. 为 DM prompt / 公开视图生成紧凑资产摘要。
5. 根据归属、状态、物理位置、检定相关性与 effect_key 去重规则计算装备检定修正。
"""

import re

from typing import Any, Dict, List, Optional, Tuple

from .state_policy import asset_keys, key
from .asset_identity import owner_binding, validate_name, normalize_location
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
    seq = max([int(getattr(state, "asset_seq", 0) or 0)] +
              [int(s[4:]) for s in existing_ids if re.fullmatch(r"AST-[0-9]{1,18}", s)])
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
    """只读查询。名称或别名存在歧义时返回 None；写入另走 resolve_update。"""
    if not asset_id.strip() and not name.strip():
        return None
    matches = [a for a in state.assets if (
        key(a.asset_id) == key(asset_id) if asset_id.strip() else key(name) in asset_keys(a)
    )]
    return matches[0] if len(matches) == 1 else None


def container_path(assets, location, child_id="", *, index=None):
    """位置 @AST-xxxx 指向容器。返回内至外的祖先，拒绝断链或成环。"""
    path, seen = [], {key(child_id)}
    if not key(location).startswith("@ast-"):
        return path
    by_id = index if index is not None else {key(a.asset_id): a for a in assets}
    if len(by_id) != len(assets):
        raise ValueError("资产编号重复，无法安全判定容器")
    while key(location).startswith("@ast-"):
        parent_id = key(location)[1:]
        if parent_id in seen or parent_id not in by_id:
            raise ValueError(f"容器循环或不存在：{location}")
        seen.add(parent_id)
        parent = by_id[parent_id]
        path.append(parent)
        location = parent.location
    return path


def resolve_update(state, upd):
    """解析命令。新增由系统编号，修改须指定编号。"""
    aid, name = upd.asset_id.strip(), upd.name.strip()
    if upd.op == "create" and aid:
        raise ValueError("新增不接收指定编号")
    if upd.op == "update" and not aid:
        raise ValueError("修改须提供资产编号")
    existing = find_asset(state, asset_id=aid) if aid else None
    if aid:
        if not existing or (name and key(name) not in asset_keys(existing)):
            raise ValueError("编号不存在、不唯一或与名称不符")
    else:
        validate_name(name)
        if upd.rename_to is not None:
            raise ValueError("新资产直接填写名称")
    if upd.rename_to is not None:
        validate_name(upd.rename_to)
    if upd.owner is not None:
        owner_binding(state, upd.owner)
    if upd.holder is not None:
        owner_binding(state, upd.holder)
    if upd.location is not None:
        container_path(state.assets, normalize_location(upd.location), aid)
    if upd.status is not None and not upd.status.strip():
        raise ValueError("状态不能为空")
    from .gear import validate_equipment
    validate_equipment(state, existing, upd)
    return existing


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
    holder: str = "",
) -> TrackedAsset:
    """登记一项新重要资产并分配唯一 AST-xxxx 编号。"""
    validate_name(name)
    clean_owner, ref = owner_binding(state, owner)
    holder, holder_ref = owner_binding(state, holder)
    clean_loc = normalize_location(location)
    container_path(state.assets, clean_loc)
    if not status.strip():
        raise ValueError("状态不能为空")
    equipped = bool(equipped and (ref or holder_ref) and not clean_loc.startswith("@AST-")
                    and not any(k in status for k in UNAVAILABLE_STATUS_KEYWORDS))
    asset_id = allocate_asset_id(state)
    clean_name = (name or "").strip() or asset_id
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
            f"领用:{holder or '无'}｜位置:{clean_loc}｜状态:{clean_status}｜"
            f"装备:{'是' if equipped else '否'}）"
        ),
        reason=clean_reason,
    )
    asset = TrackedAsset(
        asset_id=asset_id,
        name=clean_name,
        category=cat,  # type: ignore[arg-type]
        owner=clean_owner,
        owner_ref=ref,
        holder=holder,
        holder_ref=holder_ref,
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
        nm = (upd.name or "").strip()
        reason = (upd.reason or "").strip() or "剧情变化"

        try:
            existing = resolve_update(state, upd)
        except ValueError as exc:
            summaries.append(f"拒绝资产变更：{exc}")
            continue
        if existing is None:
            new_asset = register_asset(
                state,
                name=nm,
                category=upd.category or "item",
                holder=upd.holder or "",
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

        field_changes = []
        changes = {}
        if upd.rename_to is not None:
            changes["name"] = upd.rename_to.strip()
        if upd.category is not None:
            changes["category"] = upd.category
        if upd.owner is not None:
            changes["owner"], changes["owner_ref"] = owner_binding(state, upd.owner)
        if upd.holder is not None:
            changes["holder"], changes["holder_ref"] = owner_binding(state, upd.holder)
        elif changes.get("owner_ref", existing.owner_ref) != existing.owner_ref:
            changes.update(holder="", holder_ref="")
        if upd.location is not None:
            changes["location"] = normalize_location(upd.location)
        if upd.status is not None:
            changes["status"] = upd.status.strip()
        if upd.modifiers is not None:
            changes["modifiers"] = {k.strip(): v for k, v in upd.modifiers.items() if k.strip()}
        if upd.effect_key is not None:
            changes["effect_key"] = upd.effect_key.strip()
        if upd.equipped is not None:
            changes["equipped"] = upd.equipped
        if (changes.get("owner_ref", existing.owner_ref) != existing.owner_ref
                or changes.get("holder_ref", existing.holder_ref) != existing.holder_ref
                or not (changes.get("owner", existing.owner) or changes.get("holder", existing.holder))
                or key(changes.get("location", existing.location)).startswith("@ast-")
                or any(k in changes.get("status", existing.status) for k in UNAVAILABLE_STATUS_KEYWORDS)):
            changes["equipped"] = False
        if existing.template_id and changes.get("location", existing.location) not in ("随身","植入"):
            changes["equipped"] = False
        for field, value in changes.items():
            old = getattr(existing, field)
            if old == value:
                continue
            existing.history.append(AssetChangeRecord(
                round=current_round, field=field, old_value=str(old), new_value=str(value), reason=reason))
            setattr(existing, field, value)
            if field not in ("owner_ref", "holder_ref"):
                field_changes.append(f"{field}: {old}→{value}")

        if upd.equipped is False or (
            any(k in changes for k in ('owner_ref','holder_ref','location')) and not existing.equipped
        ):
            existing.slot = ''
        if field_changes:
            summaries.append(
                f"更新资产 {existing.asset_id}「{existing.name}」：{'、'.join(field_changes)}（{reason}）"
            )

    return summaries


# -------------------- Prompt 摘要 --------------------


def describe_location(asset, assets):
    """供只读终端展示，包括父容器编号和外层携带人。"""
    try:
        parents = container_path(assets, asset.location, asset.asset_id)
    except ValueError:
        return f"关系异常（{asset.location}）"
    root = parents[-1] if parents else asset
    place = root.location
    if place in PORTABLE_LOCATIONS and (root.holder or root.owner):
        place = f"{root.holder or root.owner}随身"
    return " › ".join([place, *(f"{a.name}({a.asset_id})" for a in reversed(parents))])


def format_assets_brief(state: Any, max_items: int = 12, query: str = "") -> str:
    """生成面向 DM prompt / 公开世界视图的紧凑重要资产台账摘要。"""
    assets: List[TrackedAsset] = list(getattr(state, "assets", None) or [])
    if not assets:
        return ""
    lines: List[str] = []
    index = {key(a.asset_id): a for a in assets}
    scene = key(state.scene.location)
    text = key(query)

    def priority(a):
        try:
            path = container_path(assets, a.location, a.asset_id, index=index)
        except ValueError:
            path = []
        root = path[-1] if path else a
        return (any(s in text for s in asset_keys(a)),
                any(s in text for p in path for s in asset_keys(p)),
                a.equipped, bool(scene and scene == key(root.location)),
                a.history[-1].round if a.history else -1)

    assets.sort(key=priority, reverse=True)
    for asset in assets[: max(1, max_items)]:
        parts = [f"{asset.asset_id} {asset.name}"]
        if asset.owner:
            parts.append(f"归属:{asset.owner}")
        if asset.template_id and asset.template_id in state.catalog:
            product = state.catalog[asset.template_id]
            if product.damage:
                parts.append(f"{product.skill} {product.damage} ROF{product.rof}")
            if product.capacity:
                parts.append(f'弹量{asset.loaded}/{product.capacity}')
            if asset.slot:
                parts.append('槽位'+asset.slot)
            if asset.connected:
                parts.append('智能连接')
        if asset.quantity != 1:
            parts.append(f"数量:{asset.quantity}")
        if asset.holder:
            parts.append(f"领用:{asset.holder}")
        parts.append(f"位置:{asset.location or '随身'}")
        if key(asset.location).startswith("@ast-"):
            parts.append("路径:" + describe_location(asset, assets))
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
    if key(loc).startswith("@ast-"):
        return False  # 尚在容器中，取出后才能使用
    if loc in PORTABLE_LOCATIONS:
        return True
    scene_loc = (scene_location or "").strip().lower()
    if not scene_loc:
        return False
    loc_lower = loc.lower()
    return scene_loc == loc_lower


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

    物品名称本身不会凭空产生加值，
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
        if req.kind == 'damage' and asset.template_id and asset.category == 'weapon':
            continue  # 型号的品质与智能连接只修正命中
        if not asset.modifiers or not asset.equipped or not actor_name:
            continue
        if key(asset.holder or asset.owner) != key(actor_name):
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
