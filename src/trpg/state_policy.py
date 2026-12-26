"""跑团写入边界。纯函数不改存档，校验与提交共同使用。"""
import re

from .models import SessionState

# status/location 等仍是兼容旧存档的按对象分组字段。
_GROUPS = {"status", "location", "presence", "clue", "relationship"}
_ITEMS = {"inventory", "items", "item", "道具", "物品", "背包", "物品栏"}
_RESERVED = (set(SessionState.model_fields) | _ITEMS | {
    "asset", "asset_updates", "todos", "balances", "money", "funds", "余额", "资金", "time", "时间", "clock", "sheet", "skills", "attributes",
    "resources", "hp", "mp", "san", "hum", "luck", "资产", "资产台账", "游戏时钟",
})


def key(text):
    return text.strip().casefold()


def asset_keys(asset):
    return {key(s) for s in (asset.asset_id, asset.name, *asset.aliases) if s.strip()}


def tracked_keys(state):
    return {s for asset in state.assets for s in asset_keys(asset)}


def reserved(name):
    root = re.split(r"[.:/\[]", key(name), maxsplit=1)[0].strip()
    return root in _RESERVED or root.startswith(("_", "ast-"))


def is_inventory_stat(stat):
    return key(stat) in _ITEMS


def variable_error(data, change, names):
    field, target = change.field.strip(), change.target.strip()
    direct = field == "variable"
    root = target if direct else field
    if not target or not field or target.startswith("_") or reserved(field) or reserved(root):
        return "内部或专用字段，请使用对应系统"
    if key(target) in names or key(target).startswith("ast-") or key(root) in names:
        return "登记资产必须使用 asset_updates"
    if key(root) in _GROUPS and (direct or root != key(root)):
        return "分组字段必须逐对象更新"
    if direct:
        previous = data.get(root)
    else:
        group = data.get(root, {})
        if not isinstance(group, dict):
            return "已有标量不能替换为分组"
        previous = group.get(target)
    if isinstance(previous, (dict, list)):
        return "不能用文本覆盖结构化数据"
    if previous is not None and not isinstance(previous, str):
        # 避免把布尔值 False 写成真值字符串 "false"。
        if field != "presence" or not isinstance(previous, bool):
            return "保留原有非文本数据类型"
    if field == "presence" and key(change.value) not in _PRESENCE:
        return "在场标记需使用 true/false 或 在场/离场"
    return ""


_PRESENCE = {"true": True, "false": False, "在场": True, "离场": False, "不在场": False,
             "1": True, "0": False}


def write_variable(data, change, current_round, *, audit=True):
    field, target = change.field.strip(), change.target.strip()
    group = data if field == "variable" else data.setdefault(field, {})
    old = group.get(target)
    value = _PRESENCE[key(change.value)] if field == "presence" else change.value
    group[target] = value
    if audit and old is not None and old != value:
        history = data.get("_var_history", [])
        history = history if isinstance(history, list) else []
        data["_var_history"] = (history + [dict(round=current_round, target=target,
            field=field, old=old, new=value, reason=change.reason)])[-50:]


def visible_variables(state):
    names = tracked_keys(state)
    out = {}
    for k, v in state.variables.items():
        if reserved(k) or key(k) in names:
            continue
        if isinstance(v, dict):
            v = {t: x for t, x in v.items() if key(t) not in names and not key(t).startswith("ast-")}
        out[k] = v
    return out
