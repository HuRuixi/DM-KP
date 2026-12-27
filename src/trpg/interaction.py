"""标准输入语法。预览和实际回合使用唯一解析器；身份只在回合内由服务端解析。"""

import re
from .pipeline.interfaces import ParsedPlayerInput

PUNCT = str.maketrans("（）＠／：＃＼", "()@/:#\\")
OPEN = {'"': '"', "“": "”", "‘": "’", "「": "」", "『": "』", "＂": "＂"}
OOC = re.compile(
    r"^(?:/(?:ooc|fix|correct|修正|纠正)(?=\s|:|$)|//|\(\s*(?:ooc|场外|修正|纠正)(?=[:)\s])|\(\()",
    re.I,
)


def roster(state):
    from .pipeline.scheduler import is_character_present
    from .asset_identity import actors

    return [
        dict(
            ref=ref,
            name=c.name,
            aliases=c.aliases,
            color=c.tint,
            available=c.name not in state.muted and is_character_present(state, c),
        )
        for ref, c in actors(state)
        if ref != "pc"
    ]


def parse(text, target, people):
    if not isinstance(text, str) or not isinstance(target, str):
        raise ValueError("输入参数错误")
    if len(text) > 16000 or not text.strip():
        raise ValueError("请填写 1 至 16000 字")
    raw = text
    s = text.translate(PUNCT)
    stripped = s.strip()
    if stripped.startswith("((") and "))" in stripped[:-2]:
        raise ValueError("请将 OOC 单独发送")
    if OOC.match(stripped):
        if stripped.startswith("((") and not stripped.endswith("))"):
            raise ValueError("请补全场外指令的双括号")
        return dict(
            ooc="/ooc " + stripped[2:] if stripped.startswith("//") else stripped,
            segments=[],
            paint=[],
        )
    if stripped.startswith("/"):
        raise ValueError("未知指令，请使用 /ooc 或 /fix")
    by = {"dm": dict(name="DM", available=True)}
    keys = {"dm": ["dm"]}
    for c in people:
        by[c["ref"]] = c
        for n in [c["name"], *c.get("aliases", [])]:
            if n.strip():
                keys.setdefault(n.strip().lower(), []).append(c["ref"])
    labels = sorted(keys, key=len, reverse=True)
    parts = []
    paint = []
    dest = [target]
    group = False
    needs = False
    depth = 0
    quote = ""
    start = 0
    buf = []
    i = 0

    def flush(end, kind):
        nonlocal group, needs, start
        val = "".join(buf).strip()
        buf.clear()
        if end > start:
            paint.append(dict(kind=kind, text=raw[start:end]))
        start = end
        if val:
            ids = list(dest) if kind == "speech" else []
            for ref in ids:
                if ref not in by or not by[ref]["available"]:
                    raise ValueError("交流对象已离场或不可用，请切换对象")
            parts.append(dict(kind=kind, text=val, to=ids))
            if ids:
                needs = False
            group = False
        elif kind == "action":
            raise ValueError("请填写括号内的动作")

    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s):
            buf.append(raw[i + 1])
            i += 2
            continue
        if quote:
            if ch == quote or (quote in '"”＂' and ch in '"”＂'):
                quote = ""
        elif (
            ch == "'"
            and (not i or not (s[i - 1].isascii() and s[i - 1].isalnum()))
            and "'" in s[i + 1 :]
        ):
            quote = "'"
        elif ch in OPEN:
            quote = OPEN[ch]
        elif ch == "(":
            if not depth:
                flush(i, "speech")
                depth = 1
                i += 1
                continue
            depth += 1
        elif ch == ")":
            if not depth:
                raise ValueError("缺少左括号")
            depth -= 1
            if not depth:
                i += 1
                flush(i, "action")
                continue
        elif (
            ch == "@"
            and not depth
            and not (
                i
                and re.match(r"[a-z0-9_.+-]", s[i - 1], re.I)
                and re.match(r"[\w.-]+\.[a-z]{2,}", s[i + 1 :], re.I)
            )
        ):
            flush(i, "speech")
            label = next(
                (
                    x
                    for x in labels
                    if s[i + 1 : i + 1 + len(x)].lower() == x
                    and not re.match(r"[a-z0-9_]", s[i + 1 + len(x) :], re.I)
                ),
                None,
            )
            if not label:
                raise ValueError("请选择有效的 @ 对象，普通符号可用反斜线转义")
            refs = set(keys[label])
            if len(refs) != 1:
                raise ValueError("存在同名或别名冲突，请使用唯一全名或调整别名")
            ref = refs.pop()
            if not group:
                dest = []
            if ref not in dest:
                dest.append(ref)
            group = needs = True
            i += len(label) + 1
            paint.append(dict(kind="mention", ref=ref, text=raw[start:i]))
            start = i
            continue
        buf.append(raw[i])
        i += 1
    if depth or quote:
        raise ValueError("请补全括号或引号")
    flush(i, "speech")
    if needs or not parts:
        raise ValueError("请在 @ 对象后填写台词")
    return dict(segments=parts, paint=paint)


def canonical(result, people):
    names = {"dm": "DM", **{c["ref"]: c["name"] for c in people}}
    return "".join(
        "@" + names[x["ref"]] if x["kind"] == "mention" else x["text"]
        for x in result["paint"]
    )


def classify(session, action):
    state = session.state
    people = roster(state)
    data = parse(action["text"], action.get("target", "dm"), people)
    if "ooc" in data:
        return session.pipeline.input_classifier.classify(data["ooc"], state)
    text = canonical(data, people)
    return ParsedPlayerInput(
        raw_text=text,
        clean_text=text,
        segments=data["segments"],
        paint=[dict(x, text=canonical(dict(paint=[x]), people)) for x in data["paint"]],
    )


def recipients(parts):
    return list(dict.fromkeys(ref for x in parts for ref in x["to"]))


def needs_world(parts):
    return any(x["kind"] == "action" or "dm" in x["to"] for x in parts)


def elapsed_text(parsed, fallback=""):
    """只把动作送给本地时间推断。谈及等待、旅行不等于已经执行。"""
    if not parsed or not parsed.segments:
        return parsed.clean_text if parsed else fallback
    actions = [p["text"] for p in parsed.segments if p["kind"] == "action"]
    if actions:
        return "；".join(actions)
    return "说话"
