"""会话资产身份与角色引用。只依赖跑团状态。"""
import re
import uuid

from .state_policy import key


def validate_name(name):
    if not name.strip() or key(name).startswith(("ast-", "@ast-")):
        raise ValueError("请使用非空物品名，AST- 前缀留给编号")


def normalize_location(text):
    loc = text.strip()
    if not loc:
        raise ValueError("位置不能为空")
    if key(loc).startswith(("ast-", "@ast-")):
        if not re.fullmatch(r"@AST-[0-9]{4,18}", loc, re.I):
            raise ValueError("容器位置必须写作 @AST-0001")
        return loc.upper()
    return loc


def actors(state):
    yield "pc", state.persona
    used = {"pc"}
    for i, c in enumerate(state.characters):
        ref = c.asset_actor_id
        if not ref.startswith("npc:") or ref in used:
            seed = f"{state.session_id}|{c.id or c.name}|{i}"
            ref = "npc:" + uuid.uuid5(uuid.NAMESPACE_OID, seed).hex
            while ref in used:
                ref += "_"
        used.add(ref)
        yield ref, c


def owner_binding(state, text):
    label = text.strip()
    if not label:
        return "", ""
    matches = [(actor.name, ref) for ref, actor in actors(state)
               if key(label) in {key(actor.name), *(key(a) for a in getattr(actor, "aliases", []))}]
    if len(matches) > 1:
        raise ValueError("同名角色无法确定归属，请先区分角色名称")
    if matches:
        return matches[0]
    return label, "external:" + key(label)


def sync_actor_names(state):
    """保存角色引用，改名时同步资产上的显示名。"""
    roster = dict(actors(state))
    used={c.tint for c in state.characters if c.tint>=0}
    for c in state.characters:
        if c.tint < 0:
            c.tint=next(i for i in range(len(used)+1) if i not in used)
            used.add(c.tint)
    for ref, actor in roster.items():
        if ref != "pc":
            actor.asset_actor_id = ref
    for asset in state.assets:
        if asset.owner_ref in roster:
            asset.owner = roster[asset.owner_ref].name
        if asset.holder_ref in roster:
            asset.holder = roster[asset.holder_ref].name
