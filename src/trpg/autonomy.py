"""独立角色调度、活动及权限。长活动按绝对游戏时间到期，不额外加钟。"""

import json
from uuid import uuid4
from .models import Activity, AssetUpdate
from .pipeline.scheduler import is_character_present, _is_dead_card
from .interaction import recipients
from .assets import find_asset, register_asset, apply_asset_updates, resolve_update
from .operations import post
from .gear import operate, character_action


def now(state):
    return state.game_clock.total_minutes * 60 + state.game_clock.second


def tick(state):
    for c in state.characters:
        a = c.activity
        if a and a.status == "active" and a.due <= now(state):
            a.status = "due"


def available(c, state):
    return c.name not in state.muted and not _is_dead_card(state, c)


def schedule(session, parts, mandatory=()):
    state = session.state
    tick(state)
    direct = list(dict.fromkeys([*recipients(parts), *mandatory]))
    result = []
    incidental = []
    for card in state.characters:
        if not available(card, state):
            continue
        a = card.activity
        here = is_character_present(state, card)
        if a and a.status == "due":
            result.append(card)
        elif here and (
            card.asset_actor_id in direct
            or any(
                name in x["text"]
                for x in parts
                if x["kind"] == "action"
                for name in [card.name, *card.aliases]
                if name
            )
        ):
            result.append(card)
        elif (
            here
            and (not a or a.status not in ("active", "paused"))
            and any(x["kind"] == "action" for x in parts)
        ):
            if session.rng.random() < card.initiative * 0.25:
                incidental.append(card)
    result.sort(
        key=lambda c: (
            direct.index(c.asset_actor_id)
            if c.asset_actor_id in direct
            else len(direct)
        )
    )
    return result + incidental[: max(0, 3 - len(result))]


def brief(state, c):
    activity = c.activity.model_dump_json() if c.activity else "空闲"
    funds = {
        k: state.accounts.balances[k]
        for k in state.wallet_refs.get(c.asset_actor_id, [])
        if k in state.accounts.balances
    }
    return f"""只控制本人。本人活动 {activity}，游戏时间 {state.scene.time}，本人账户 {funds}。主动性 {c.initiative}，健谈度 {c.talkativeness}。没有值得展示的新行为只输出【静默】。有行为时每行以【动作】或【台词】开头，可以只有动作。禁止替其他人行动、发言、宣布未知结果。被直接询问时自然回应，别每次都闲聊。禁止读取他人私人终端。长期自主行为只在有动机时发起。
如有实际状态变化在末尾另起一行写 <<<ACTION>>> 加一个 JSON，op 可为 equip/unequip/consume/take/put（id 为资产号，仅限本人有权操作的随身物品及当前地点），start/leave（title、seconds，外出 leave 还需 place，到期返回），pause/resume/cancel，finish/fail（活动到期结算），attempt（title 需世界裁决），buy（name 和 account，提交购物意向，等待世界报价）。有风险先尝试，不能自行判定成功。"""


def command(session, c, raw):
    state = session.state
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("op"), str):
        raise ValueError("指令无效")
    ref = c.asset_actor_id
    op = data.get("op")
    t = now(state)
    a = c.activity
    title = str(data.get("title", "")).strip()[:96]
    if (
        a
        and a.away
        and a.status in ("active", "paused", "due")
        and op not in ("pause", "resume", "finish", "fail", "cancel")
    ):
        raise ValueError("外出时不能操作主场景")
    if op in ("start", "leave"):
        seconds = data.get("seconds")
        if (
            not title
            or type(seconds) != int
            or not 1 <= seconds <= 604800
            or (a and a.status in ("active", "paused", "due"))
        ):
            raise ValueError("活动冲突或耗时不合法")
        place = (
            str(data.get("place", "")).strip()
            if op == "leave"
            else state.scene.location
        )
        if op == "leave" and not place:
            raise ValueError("外出需要地点")
        c.activity = Activity(
            id=uuid4().hex,
            title=title,
            started=t,
            due=t + seconds,
            place=place,
            away=op == "leave",
        )
        return title + " · " + place
    if a and op == "pause" and a.status == "active":
        a.paused = t
        a.status = "paused"
    elif a and op == "resume" and a.status == "paused":
        a.due += t - a.paused
        a.paused = None
        a.status = "active"
    elif a and op == "cancel" and a.status in ("active", "paused", "due"):
        a.status = "cancelled"
    elif a and op in ("finish", "fail") and a.status == "due":
        a.status = "done" if op == "finish" else "failed"
    elif op in ("equip", "unequip", "consume", "take", "put"):
        aid = data.get("id")
        item = find_asset(state, asset_id=aid) if isinstance(aid, str) else None
        product = state.catalog.get(item.template_id) if item else None
        public = bool(
            item
            and product
            and product.stack
            and 0 < product.price <= 50
            and item.owner_ref.startswith("external:")
            and not item.holder_ref
            and state.scene.location
            and item.location == state.scene.location
            and op == "consume"
        )
        if (
            not item
            or not ref
            or not public
            and ((item.holder_ref or item.owner_ref) != ref or item.owner_ref == "pc")
        ):
            raise ValueError("未获使用许可")
        aid = item.asset_id
        if aid in session.claims:
            raise ValueError("本回合该物品已被操作")
        if op in ("equip", "unequip"):
            note = character_action(state, c, raw)
        elif op == "consume" and (public or item.location == "随身"):
            operate(state, aid, op, 1)
            note = "消耗 " + item.name
        elif (
            (
                op == "take"
                and item.location == state.scene.location
                or op == "put"
                and item.location == "随身"
            )
            and state.scene.location
            and item.category not in ("vehicle", "cyberware")
        ):
            u = AssetUpdate(
                asset_id=aid,
                location="随身" if op == "take" else state.scene.location,
                equipped=False,
                reason=c.name + "取放",
            )
            resolve_update(state, u)
            note = "；".join(apply_asset_updates(state, [u], current_round=state.round))
        else:
            raise ValueError("位置或类型不符")
        session.claims.add(aid)
        return note
    elif op == "attempt" and title:
        session.requests.append((c, title, None))
        return "待裁决"
    elif op == "buy":
        account = data.get("account")
        name = str(data.get("name", "")).strip()[:60]
        if not name or account not in state.wallet_refs.get(ref, []):
            raise ValueError("无权支配此账户")
        session.requests.append((c, "购买 " + name, (account, name)))
        return "待核价"
    else:
        raise ValueError("不允许的活动变更")
    return (
        a.title
        + " · "
        + {
            "paused": "暂停",
            "active": "继续",
            "cancelled": "取消",
            "done": "结束",
            "failed": "失败",
        }[a.status]
    )


def purchase(state, c, order, price):
    key, name = order
    if (
        type(price) != int
        or price <= 0
        or key not in state.wallet_refs.get(c.asset_actor_id, [])
        or state.accounts.balances.get(key, 0) < price
    ):
        raise ValueError("报价或可用余额不符")
    item = register_asset(
        state, name, owner=c.name, reason="本人购买", current_round=state.round
    )
    post(state, key, -price, "购买 " + item.name)
    return item.asset_id


def resolve_requests(session):
    """每个同伴只允许一次附带请求，检定后不再次调度整队。"""
    for c, title, order in session.requests:
        messages, _ = session._assemble_dm_context()
        messages.append(
            dict(
                role="user",
                content=c.name
                + "尝试："
                + title
                + "。只裁决这项请求，禁止重复上一动作和时间；不可替同伴写反应。"
                + (
                    "有货且可成交则单独一行【报价】加正整数价格，绝不直接登记或扣款。无货不报价。"
                    if order
                    else "需要检定时仅对该同伴发起。"
                ),
            )
        )
        session.price = None
        session.quoting = bool(order)
        try:
            patch = yield from session._stream_dm_turn(messages=messages)
        finally:
            session.quoting = False
        if (
            patch.time_advance_seconds is not None
            or patch.time_advance_minutes is not None
        ):
            from .world_clock import turn_seconds

            session.parallel_seconds = max(
                session.parallel_seconds, turn_seconds("", session.state.game_clock, patch)
            )
        if order and session.price is not None:
            try:
                result = "入账 " + purchase(session.state, c, order, session.price)
            except ValueError as exc:
                result = "交易未完成：" + str(exc)
            yield {
                "type": "message",
                "message": session.add_system_note(
                    result, meta={"private": c.asset_actor_id}
                ).model_dump(),
            }
        for req in patch.check_requests:
            if not order and req.actor == c.name:
                result, note = session._resolve_check(req)
                yield {"type": "check_result", "result": result.model_dump()}
                yield {"type": "message", "message": note.model_dump()}
                follow, _ = session._assemble_dm_context()
                follow.append(
                    dict(
                        role="user",
                        content="仅根据刚完成的检定说明客观结果，禁止再发起检定。",
                    )
                )
                yield from session._stream_dm_turn(messages=follow)
                break
    session.requests.clear()
