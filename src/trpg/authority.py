"""叙事边界。仅通过检查的片段可显示，未知外界结果留给裁决。"""

import re
from .interaction import roster


def dm_rules(state):
    names = [x["name"] + " / " + " / ".join(x["aliases"]) for x in roster(state)]
    return (
        """正文按行输出，环境或客观结果用【场景】开头，普通人物用【NPC 姓名｜动作】或【NPC 姓名｜台词】开头。无需旁白可只写【静默】。保留原状态补丁分隔符及协议。不要重复玩家输入，不能替独立角色写任何主动动作、反应、神态、沉默、想法或台词，也不能使用她、他等代词代演。保护名单："""
        + "；".join([state.persona.name, *names])
        + """。@DM 后的台词交给普通 NPC。其他 @ 只供观察，不替人作答。独立角色与玩家的物品不得擅自转手。并行行动耗时取最长，不能累加。对具体同伴的互动或威胁，另起一行输出【通知】姓名。"""
    )


def violates(text, state, self_card=None, npc=""):
    names = [state.persona.name, "你"] + (
        ["同伴", "队友"] if not self_card and state.characters else []
    )
    for c in state.characters:
        if c is not self_card:
            names.extend([c.name, *c.aliases])
    for n in names:
        if not n:
            continue
        if n.casefold() == npc.casefold():
            return True
        key = re.escape(n)
        if n.isascii():
            key = r"(?<![A-Za-z])" + key + r"(?![A-Za-z])"
        # 标准旁白中明确的受保护主语需要改写成客观结果。
        if n != "你" and re.search(
            r"(?:^|[。！？；\n（])\s*"
            + key
            + r"(?!发现了|检定|的|被|受到|遭到|身旁|面前|身后|附近|脚下|手中|所在|周围|前方|身上|头顶|旁边|眼前|[。？！])",
            text,
            re.I,
        ):
            return True
        if re.search(
            key
            + r"(?:[：:]|[，、\s]*(?:也|又|正|已经|立刻|随即|轻轻|慢慢|默默|突然|一边|没有|抬手|伸手|转身|低头|跟着|看向|靠|走|点头|摇头|笑|皱|眨|抬|推|拉|拿|拎|放|弯|说|答|问|开口|喊|沉默|站|坐|蹲|望|看|把|接|掏|端|侧|垂|扭|摸|耸|朝|从|向|盯|扫|想|决定|感到|意识到|发觉|脱|穿|搂|抱|迈|挪|递|打开|掀|叹|挑|敲|停|吃|喝|洗|回应|回头|的(?:眼神|表情|嘴角|目光|眉头|声音)))",
            text,
            re.I,
        ):
            return True
    return bool(
        not self_card
        and not npc
        and re.search(
            r"(?:^|[。；！])\s*[她他](?:抬|低|看|转|说|笑|点|把|接|拿|走|站|伸|朝|皱|靠|推|放|问|摇|回答|没)",
            text,
        )
    )


def decode(text, state, card=None):
    segments = []
    notices = []
    quote = None
    if text.strip() in ("【静默】", "<SILENT>", "[SILENT]", ""):
        return [], [], None
    if (
        not card
        and text.startswith(("她", "他"))
        and not text.startswith(("他们", "她们", "她的", "他的"))
    ):
        raise ValueError("旁白缺少明确主体")
    if card and text.startswith(("（", "(")):
        text = re.sub(r"^([（(][^）)]*[）)])(.+)", r"\1\n\2", text)
    for line in text.strip().splitlines():
        line = line.strip()
        if not line or line == "【静默】":
            continue
        if not card and line.startswith("【报价】"):
            v = line[4:].strip()
            if v.isdecimal() and len(v) < 10:
                quote = int(v)
            continue
        if not card and line.startswith("【通知】"):
            notices.extend(
                c.asset_actor_id for c in state.characters if c.name == line[4:].strip()
            )
            continue
        m = re.match(r"^【(?:NPC\s+([^｜|】]+)[｜|])?(场景|动作|台词)】(.*)", line)
        npc = ""
        if m:
            npc = (m[1] or "").strip()
            typ = {"动作": "action", "台词": "speech", "场景": "narration"}[m[2]]
            line = m[3].strip()
        else:
            typ = (
                "action"
                if card and line.startswith(("（", "("))
                else "speech"
                if card
                else "narration"
            )
        if (card and (npc or typ == "narration")) or (
            not card and typ != "narration" and not npc
        ):
            raise ValueError("非法发言主体")
        if npc and (len(npc) > 32 or violates("", state, card, npc)):
            raise ValueError("冒用角色")
        if re.match(r"^(?:[^：:]{1,30})[：:]", line) and violates(
            line, state, card, npc
        ):
            raise ValueError("冒用发言身份")
        if typ != "speech" and violates(line, state, card, npc):
            raise ValueError("越权动作")
        if (
            typ == "speech"
            and re.search(r"^[^：:]{1,20}[：:]|[（(]", line)
            and violates(line, state, card, npc)
        ):
            raise ValueError("越权台词")
        if typ == "action":
            line = "（" + line.strip("()（）") + "）"
        if line:
            segments.append(dict(kind=typ, text=line, npc=npc))
    return segments, notices, quote


def display(parts):
    return "\n".join(
        (x["npc"] + "：" if x.get("npc") else "") + x["text"] for x in parts
    )


def approved_events(msg):
    yield {"type": "message_start", "id": msg.id, "name": msg.name, "kind": msg.kind}
    for line in msg.content.splitlines(keepends=True):
        yield {"type": "token", "id": msg.id, "text": line}


def protect_dm(session, patch, messages):
    """拒绝越权稿时连同状态补丁一并废弃，重试至多一次。"""
    for attempt in range(2):
        try:
            parts, alerts, price = decode(patch.narration, session.state)
            if alerts:
                session.alerts.update(alerts)
            session.price = price
            patch.narration = display(parts)
            return patch, parts
        except ValueError:
            if attempt:
                break
            retry = [
                *(messages or []),
                dict(
                    role="user",
                    content="撤回越权稿。只描述外界及普通人物，不得代演独立角色。"
                    + dm_rules(session.state),
                ),
            ]
            for kind, value in session.dm.narrate_stream(
                session.state, messages=retry, is_ooc=False
            ):
                if kind == "patch":
                    patch = value
    raise ValueError("DM 两次越权，已撤回本回合，请重试")
