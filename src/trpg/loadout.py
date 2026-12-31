"""玩家管理界面。装备、库存及场地均引用会话对象，预览使用隔离副本。"""

from hashlib import sha256
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from .asset_identity import actors
from .assets import find_asset, register_asset, _is_asset_usable
from .gear import operate, project_gear
from .models import AssetChangeRecord, CheckRequest
from . import hq
from .rules.cpred import CyberpunkRedRuleset

WEAPONS = ("w1", "w2", "w3")
DEVICES = ("terminal", "radio", "device", "quick")


class CombatPort(Protocol):
    """未来战斗事务的调用约定。暂不注册任何对外端点或推断聊天事件。"""

    def spend_rounds(
        self, actor_id: str, weapon_id: str, amount: int, event_id: str
    ) -> None: ...
    def ablate(
        self, armor_id: str, zone: Literal["head", "body"], amount: int, event_id: str
    ) -> None: ...
    def repair(self, asset_id: str, event_id: str) -> None: ...
    def malfunction(self, asset_id: str, event_id: str) -> None: ...


class Command(BaseModel):
    op: Literal[
        "equip",
        "remove",
        "hold",
        "stow",
        "reload",
        "connect",
        "power",
        "transfer",
        "build",
        "decorate",
        "install",
        "uninstall",
        "consume",
    ]
    actor: str = "pc"
    target: str = Field(default="", max_length=100)
    dest: str = Field(default="", max_length=200)
    count: int = Field(default=1, gt=0, le=10000000)
    value: str = Field(default="", max_length=240)
    revision: str
    preview: bool = False


def sockets(a, p):
    if p and p.implant:
        return []
    if a.category == "weapon":
        return list(WEAPONS)
    if p and (p.head or p.body):
        return [k for k in ("head", "body", "power") if getattr(p, k)]
    return [k for k in p.sockets if k in DEVICES] if p else []


def holder(a):
    return a.holder_ref or a.owner_ref


def carried(a, ref):
    return holder(a) == ref and a.location == "随身"


def reconcile(state):
    """旧穿脱入口也经过此投影。未手持的武器占用携行槽，不产生效果。"""
    used = {}
    for a in state.assets:
        p = state.catalog.get(a.template_id)
        if not p or p.implant:
            continue
        if a.location != "随身" or not a.quantity or not _is_asset_usable(a):
            a.slot, a.equipped = "", False
            continue
        choices = sockets(a, p)
        if not choices:
            continue
        if not a.equipped and a.category != "weapon":
            a.slot = ""
        if not a.slot and not a.equipped:
            continue
        occupied = used.setdefault(holder(a), set())
        if a.category == "weapon":
            if a.slot not in choices or a.slot in occupied:
                a.slot = next((k for k in choices if k not in occupied), "")
            if not a.slot:
                raise ValueError("三个武器槽已满，请先卸下武器")
            occupied.add(a.slot)
        else:
            if occupied.intersection(choices):
                raise ValueError("同一装备位置不可重复占用")
            a.slot = choices[0]
            occupied.update(choices)


def update(state, a, **kwargs):
    for field, new in kwargs.items():
        old = getattr(a, field)
        if old != new:
            a.history.append(
                AssetChangeRecord(
                    round=state.round,
                    field=field,
                    old_value=str(old),
                    new_value=str(new),
                    reason="队伍管理",
                )
            )
            setattr(a, field, new)


def storage_options(s):
    result = {}
    for a in s.assets:
        p = s.catalog.get(a.template_id)
        if a.category != "vehicle" and not (p and p.storage):
            continue
        loc = a.location
        here = s.scene.location == loc or any(
            hq.accessible(s, place) and loc in [place.location, *place.nearby]
            for place in s.places.values()
        )
        if any(
            not place.controlled and loc == place.location
            for place in s.places.values()
        ):
            here = False
        result["@" + a.asset_id] = dict(
            name=a.name,
            location=loc,
            here=here and _is_asset_usable(a),
            vehicle=a.category == "vehicle",
        )
    for id, place in s.places.items():
        result[place.location] = dict(
            name=place.name,
            location=place.location,
            here=hq.accessible(s, place),
            site=id,
        )
    return result


def transfer(s, c, a, p, actor):
    dest = c.dest
    party = dict(actors(s))
    if dest == "随身":
        dest = c.actor
    stores = storage_options(s)
    src = holder(a) if a.location == "随身" else a.location

    def allowed(k):
        return k in party or stores.get(k, {}).get("here", False)

    if not allowed(src) or not allowed(dest) or src == dest:
        raise ValueError("位置相同、不可达或未获授权")
    if (
        a.installed_at
        or a.category in ("vehicle", "cyberware")
        or (p and (p.implant or p.storage))
        or any(x.location == "@" + a.asset_id for x in s.assets)
    ):
        raise ValueError("载具、植入物、固定设备不可搬动")
    if c.count > a.quantity or (c.count < a.quantity and not (p and p.stack)):
        raise ValueError("数量无效")
    if a.slot or a.equipped:
        update(s, a, slot="", equipped=False, connected=False)
    who, ref = (
        (party[dest].name, dest)
        if dest in party
        else (("", "") if p and p.stack else (a.holder, a.holder_ref))
    )
    loc = "随身" if dest in party else dest
    match = None
    if p and p.stack and not a.installed_at:
        match = next(
            (
                x
                for x in s.assets
                if x is not a
                and x.location == loc
                and not x.equipped
                and not x.installed_at
                and x.template_id == a.template_id
                and x.owner_ref == a.owner_ref
                and x.status == a.status
                and x.holder_ref == ref
                and x.name == a.name
            ),
            None,
        )
    if match or c.count < a.quantity:
        if not match:
            match = register_asset(
                s,
                a.name,
                a.category,
                a.owner,
                loc,
                a.status,
                holder=who,
                notes=a.notes,
                current_round=s.round,
                reason="拆分 " + a.asset_id,
            )
            match.template_id, match.quantity = a.template_id, 0
        update(s, match, quantity=match.quantity + c.count)
        update(s, a, quantity=a.quantity - c.count)
    else:
        update(s, a, location=loc, holder=who, holder_ref=ref)


def assign(s, a, c, bag, p):
    choices = sockets(a, p)
    if c.dest not in choices or not _is_asset_usable(a):
        raise ValueError("该槽位不兼容或装备不可用")
    if a.category == "weapon":
        other = next((x for x in bag if x.slot == c.dest and x is not a), None)
        active = a.equipped or (other and other.equipped and not a.slot)
        if other:
            update(s, other, slot=a.slot, equipped=bool(a.slot and other.equipped))
        update(s, a, slot=c.dest, equipped=bool(active))
    else:
        for x in bag:
            if (
                x is not a
                and x.slot
                and set(choices).intersection(sockets(x, s.catalog.get(x.template_id)))
            ):
                update(s, x, slot="", equipped=False)
        update(s, a, slot=choices[0], equipped=True)


def execute(s, c):
    actor = dict(actors(s)).get(c.actor)
    if not actor or not actor.sheet or s.phase != "idle" or s.pending_checks:
        raise ValueError("当前角色或回合状态不允许操作")
    if c.op in ("build", "decorate", "install", "uninstall"):
        hq.apply(s, c)
        return
    a = find_asset(s, asset_id=c.target)
    if not a or not a.quantity:
        raise ValueError("物品不存在或已用完")
    p = s.catalog.get(a.template_id)
    bag = [x for x in s.assets if carried(x, c.actor) and x.quantity]
    if c.op == "equip" and a not in bag:
        if not p or c.dest not in sockets(a, p) or p.stack:
            raise ValueError("堆叠耗材请先放入背包，再设为快捷物品")
        transfer(
            s, c.model_copy(update={"dest": c.actor, "count": a.quantity}), a, p, actor
        )
        bag.append(a)
    if c.op == "transfer":
        transfer(s, c, a, p, actor)
    elif a not in bag or not p or p.implant:
        raise ValueError("必须是本人随身且带有有效型号的物品")
    elif c.op == "consume":
        operate(s, a.asset_id, "consume", c.count)
    elif c.op == "equip":
        assign(s, a, c, bag, p)
    elif c.op == "remove" and a.slot:
        update(s, a, slot="", equipped=False)
    elif c.op in ("hold", "stow") and a.slot in WEAPONS:
        if c.op == "hold":
            for other in bag:
                if other.category == "weapon" and other is not a:
                    update(s, other, equipped=False)
        update(s, a, equipped=c.op == "hold")
    elif c.op == "reload" and a.slot in WEAPONS and p.ammo:
        need = p.capacity - a.loaded
        before = need
        for x in bag:
            if x.template_id == p.ammo and need > 0 and _is_asset_usable(x):
                take = min(need, x.quantity)
                update(s, x, quantity=x.quantity - take)
                need -= take
        if need == before:
            raise ValueError("弹匣已满或随身没有可用的兼容弹药")
        update(s, a, loaded=p.capacity - need)
    elif c.op in ("connect", "power") and a.equipped:
        operate(s, a.asset_id, c.op)
    else:
        raise ValueError("该物品不支持此操作")
    project_gear(s)


def view(s):
    rows = []
    rules = CyberpunkRedRuleset()
    for ref, actor in actors(s):
        sheet = actor.sheet
        if not sheet:
            continue
        d = sheet.derived
        stats = {
            "头部 SP": d.get("护甲SP_头部", 0),
            "身体 SP": d.get("护甲SP_躯干", 0),
            "有效力量": d.get("有效力量", sheet.attributes.get("BODY", 0)),
        }
        for k in ("REF", "DEX", "MOVE"):
            stats[k] = sheet.attributes.get(k, 0) + d.get(
                "移动修正" if k == "MOVE" else k + "修正", 0
            )
        skills = {}
        for k in sheet.skills:
            req = CheckRequest(actor=actor.name, kind="skill", target=k)
            base, desc, wound, _, bonus, _, _ = rules.check_parts(
                req, sheet, s.assets, s.scene.location, k
            )
            skills[k] = dict(
                value=base + wound + bonus,
                detail=f"{desc}　装备 {bonus:+d}　伤势 {wound:+d}",
            )
        rows.append(dict(ref=ref, name=actor.name, stats=stats, skills=skills))
    assets = [
        dict(
            **a.model_dump(exclude={"history"}),
            sockets=sockets(a, s.catalog.get(a.template_id)),
            usable=_is_asset_usable(a),
        )
        for a in s.assets
        if a.quantity
    ]
    result = dict(
        actors=rows,
        assets=assets,
        boxes=storage_options(s),
        here=s.scene.location,
        places=s.places,
        facilities=hq.FACILITIES,
        hq_ip=hq.balance(s),
        hq_log=s.hq_log,
        catalog=s.catalog,
        round=s.round,
    )
    result["revision"] = sha256(str(result).encode()).hexdigest()
    return result
