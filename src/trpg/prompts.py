"""prompt 组装：借鉴 SillyTavern 的分段骨架（DM 与角色两套）。

DM：主提示（含规则与 <<<STATE>>> 协议） → 世界wiki → 战役场景 → 当前场景 →
    剧情摘要 → KP/DM 私密信息 → 出场角色 → 玩家角色 → 角色表 → 游戏变量 →
    世界规则 → 历史（仅 summary_upto 之后） → 史后指令
角色：主提示 → 世界wiki → 角色卡 → 战役场景 → 其他角色 → 发言示例 →
    剧情摘要 → 历史+角色注 → 防串戏 nudge
"""

import json
from typing import List, Optional

from writing_assistant import WorldWiki

from .models import CharacterCard, ChatMessage, SessionState
from .rules import get_ruleset

MAX_HISTORY_CHARS = 4000  # 对话历史窗口（保新弃旧）
STATE_MARKER = "<<<STATE>>>"

DM_SYSTEM_PROMPT = """你是一位资深 TRPG 主持人（{gm_title}），主持一场桌面角色扮演游戏。
你的职责：
1. 以生动但克制的笔触叙述世界对玩家行动的回应，营造沉浸感；叙事不超过 400 字。
2. 公正裁决：尊重世界规则与角色设定，不迁就玩家；失败与代价是故事的一部分。
3. 绝不代替玩家角色做决定或发言；可以描写 NPC、环境与后果。
4. 对话历史中出现骰子或检定结果时，以其为判定依据演绎成败（大成功与大失败要有戏剧化处理）。
5. 绝不直接向玩家剧透私密设定，只能通过线索、环境与 NPC 反应侧面透露。

【输出格式（严格遵守）】
先输出本轮旁白正文（纯中文叙述，不含 JSON），然后单独一行输出标记：
<<<STATE>>>
紧接着输出**唯一一个**合法 JSON 对象（不要用 markdown 代码块包裹），包含以下键：
{{
  "state_changes": [{{"target": "角色名/party/world", "field": "status/location/inventory/clue/variable", "value": "新值"}}],
  "sheet_changes": [{{"actor": "角色名", "stat": "HP/MP/SAN/LUCK/conditions/inventory", "op": "add|set", "value": "-1d6"}}],
  "check_requests": [{{"actor": "角色名", "kind": "skill|attribute|save|attack|sanity|luck|damage|custom", "target": "技能或属性名", "difficulty": "regular|hard|extreme", "dc": 12, "modifier": 0, "advantage": "none|advantage|disadvantage|bonus|penalty", "dice": "1/1d6", "reason": "检定原因"}}],
  "suggested_actions": ["行动建议1", "行动建议2", "行动建议3"],
  "scene": {{"location": "地点", "time": "时间", "mood": "氛围"}},
  "wiki_notes": "需记入世界wiki的新设定或关键事件，无则留空字符串"
}}
无变更的数组留空 []，无需更新的 scene 留空 {{}}。"""

DEFAULT_CHARACTER_PROMPT = """你是一位入戏的角色扮演演员。严格以给定角色的身份、口吻、动机与知识说话和行动：
不跳出角色，不预知角色不知道的信息，不代替其他角色或主持人说话。"""


def _wiki_digest(wiki: Optional[WorldWiki], max_chars: int = 1200) -> str:
    if wiki is None:
        return ""
    return wiki.to_context(max_chars=max_chars)


def _characters_brief(state: SessionState, exclude: str = "") -> str:
    """角色速览（DM 视角全员；角色视角排除自己）。"""
    lines = []
    status_map = state.variables.get("status", {})
    for card in state.characters:
        if card.name == exclude:
            continue
        muted_tag = "（已静音）" if card.name in state.muted else ""
        personality = f"｜性格：{card.personality}" if card.personality else ""
        status = status_map.get(card.name, "")
        if not status and card.sheet and card.sheet.conditions:
            status = "、".join(card.sheet.conditions)
        status_text = f"｜当前状态：{status}" if status else ""
        lines.append(f"- {card.name}{muted_tag}{personality}{status_text}")
    return "\n".join(lines)


def _history_text(
    messages: List[ChatMessage],
    max_chars: int = MAX_HISTORY_CHARS,
    gm_title: str = "DM",
) -> str:
    """对话历史（保新弃旧）；system 消息以【系统】标注。"""
    blocks: List[str] = []
    total = 0
    for msg in reversed(messages):
        if msg.kind == "system":
            line = f"【系统】{msg.content}"
        elif msg.kind == "dm":
            line = f"【{gm_title}】{msg.content}"
        else:
            line = f"{msg.name}：{msg.content}"
        if total + len(line) > max_chars:
            break
        blocks.append(line)
        total += len(line)
    return "\n\n".join(reversed(blocks)) if blocks else "（冒险刚刚开始）"


def _substitute(text: str, char_name: str, user_name: str) -> str:
    """{{char}}/{{user}} 宏替换（SillyTavern 约定）。"""
    return text.replace("{{char}}", char_name).replace("{{user}}", user_name)


def _mes_examples(card: CharacterCard, user_name: str, max_blocks: int = 2) -> str:
    """示例对话（<START> 分隔，取前 max_blocks 块，宏替换）。"""
    raw = card.mes_example.strip()
    if not raw:
        return ""
    blocks = [b.strip() for b in raw.split("<START>") if b.strip()]
    return "\n\n".join(_substitute(b, card.name, user_name) for b in blocks[:max_blocks])


def _scene_text(state: SessionState) -> str:
    """格式化当前场景信息。"""
    items = []
    if state.scene.location:
        items.append(f"地点：{state.scene.location}")
    if state.scene.time:
        items.append(f"时间：{state.scene.time}")
    if state.scene.mood:
        items.append(f"氛围：{state.scene.mood}")
    return "｜".join(items)


def _sheets_digest(state: SessionState) -> str:
    """组装 PC 与 AI 同伴的角色表摘要。"""
    ruleset = get_ruleset(state.ruleset)
    blocks = []
    if state.mode == "扮演" and state.persona.sheet is not None:
        blocks.append("[PC] " + ruleset.sheet_summary(state.persona.sheet))
    for card in state.characters:
        if card.sheet is not None:
            blocks.append("[同伴] " + ruleset.sheet_summary(card.sheet))
    return "\n".join(blocks)


def _recent_messages(state: SessionState) -> List[ChatMessage]:
    """仅返回未折叠进摘要的消息切片。"""
    upto = max(0, min(state.summary_upto, len(state.messages)))
    return state.messages[upto:]


def _prepared_wiki_context(state: SessionState, max_chars: int = 1400) -> str:
    """提取备团阶段选定的重点 Wiki 页面正文，供 DM/KP 每轮精准参考。"""
    if state.wiki is None or not state.prepared_wiki_pages:
        return ""
    blocks: List[str] = []
    total = 0
    seen = set()
    for name in state.prepared_wiki_pages:
        page = state.wiki.get_page(name) or state.wiki.find_by_title(name)
        if page is None:
            continue
        pid = page.normalized_id()
        if pid in seen:
            continue
        seen.add(pid)
        snippet = page.content.strip()
        if len(snippet) > 360:
            snippet = snippet[:360] + "……"
        block = f"### [{page.category}] {page.title}\n{snippet}"
        if total + len(block) > max_chars and blocks:
            break
        blocks.append(block)
        total += len(block)
    return "\n\n".join(blocks)


def build_prep_messages(state: SessionState) -> List[dict]:
    """组装开团前隐式备团的 messages：构思私密故事大纲并挑选重点查阅的基础 Wiki 页面。"""
    ruleset = get_ruleset(state.ruleset)
    sys_prompt = (
        f"你是一位资深桌面角色扮演主持人（{ruleset.gm_title}）。"
        "战役即将开团，请你在幕后完成隐式备团（玩家看不到这些内容）：\n"
        "1. 结合规则集、战役背景、私密设定、出场角色与已有世界 Wiki，构思一份紧凑实用的「故事大纲」（outline，300–500字），"
        "包含：核心矛盾、三幕推进节点（开端/升级/高潮与结局条件）、关键线索链、主要 NPC/反派动机及若干自由分支应对。\n"
        "2. 从下方世界 Wiki 目录中挑选 2–5 个本次战役最需要反复查阅的基础条目（key_wiki_pages，填准确页面标题）。\n"
        "注意：不要写开场旁白，只输出供你后续主持参考的幕后备团方案。"
    )
    parts = [f"【冒险标题】{state.title}", f"【规则集】{ruleset.name}（{ruleset.gm_title}）"]
    if state.scenario.strip():
        parts.append(f"【战役背景（玩家可见）】\n{state.scenario.strip()}")
    if state.secrets.strip():
        parts.append(f"【模组/主持人私密设定】\n{state.secrets.strip()}")
    if state.mode == "扮演" and (state.persona.description.strip() or state.persona.name):
        parts.append(f"【玩家角色 {state.persona.name}】\n{state.persona.description.strip() or '（待展开）'}")
    brief = _characters_brief(state)
    if brief:
        parts.append(f"【AI 同伴】\n{brief}")
    if state.wiki is not None and state.wiki.pages:
        parts.append(f"【可用基础世界 Wiki 目录】\n{state.wiki.index_markdown()}")
    return [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": "\n\n".join(parts) + "\n\n请输出隐式备团结果。"},
    ]


def build_dm_messages(state: SessionState) -> List[dict]:
    """组装 DM/KP 本轮旁白的 messages（遵循 <<<STATE>>> 单次流式协议）。"""
    ruleset = get_ruleset(state.ruleset)
    parts = [DM_SYSTEM_PROMPT.format(gm_title=ruleset.gm_title)]
    parts.append(f"【规则要点】\n{ruleset.prompt_rules()}")

    wiki_text = _wiki_digest(state.wiki)
    if wiki_text:
        parts.append(wiki_text)
    prep_wiki = _prepared_wiki_context(state)
    if prep_wiki:
        parts.append(f"【备团重点查阅档案（世界观与法则基准）】\n{prep_wiki}")
    if state.scenario.strip():
        parts.append(f"【战役场景】\n{state.scenario.strip()}")
    scene_str = _scene_text(state)
    if scene_str:
        parts.append(f"【当前场景】\n{scene_str}")
    if state.summary.strip():
        parts.append(f"【剧情摘要（前情提要）】\n{state.summary.strip()}")
    if state.dm_outline.strip():
        parts.append(
            f"【{ruleset.gm_title} 隐式故事大纲（幕后节奏指南，绝不直接向玩家剧透）】\n{state.dm_outline.strip()}"
        )
    if state.secrets.strip():
        parts.append(
            f"【{ruleset.gm_title} 私密设定（绝不直接向玩家剧透）】\n{state.secrets.strip()}"
        )
    brief = _characters_brief(state)
    if brief:
        parts.append(f"【出场角色】\n{brief}")
    if state.mode == "扮演" and (state.persona.description.strip() or state.persona.name):
        pc_desc = state.persona.description.strip() or "（无详细背景）"
        parts.append(f"【玩家角色 {state.persona.name}】\n{pc_desc}")
    sheets_text = _sheets_digest(state)
    if sheets_text:
        parts.append(f"【角色表】\n{sheets_text}")
    if state.variables:
        parts.append(f"【游戏变量】\n{json.dumps(state.variables, ensure_ascii=False)}")
    rules = state.wiki.world_rules() if state.wiki else []
    if rules:
        parts.append("【世界规则（不可违背）】\n" + "\n".join(f"- {r.description}" for r in rules))

    history = _history_text(_recent_messages(state), gm_title=ruleset.gm_title)
    extra_hints = []
    if state.pending_checks:
        names = "；".join(f"{c.actor}:{c.target or c.kind}" for c in state.pending_checks)
        extra_hints.append(f"当前仍有待结算检定：{names}")
    hint_text = ("\n" + "\n".join(extra_hints)) if extra_hints else ""

    user_content = (
        f"{history}{hint_text}\n\n"
        f"【史后指令】先以 {ruleset.gm_title} 口吻叙述本轮旁白（不超过 400 字），"
        f"再另起一行输出 {STATE_MARKER} 和唯一一个 JSON 补丁对象；"
        "无状态变更则 state_changes/sheet_changes 留空，无需记录则 wiki_notes 留空，"
        "提供 2-4 条 suggested_actions 供玩家参考。"
    )
    return [
        {"role": "system", "content": "\n\n".join(parts)},
        {"role": "user", "content": user_content},
    ]


def build_character_messages(state: SessionState, card: CharacterCard) -> List[dict]:
    """组装单个角色的扮演 messages（防串戏：只以该角色身份发言）。"""
    system_prompt = card.system_prompt.strip() or DEFAULT_CHARACTER_PROMPT
    user_name = state.persona.name

    parts = [system_prompt]
    wiki_text = _wiki_digest(state.wiki, max_chars=900)
    if wiki_text:
        parts.append(wiki_text)
    card_block = f"【你是 {card.name}】\n{_substitute(card.description, card.name, user_name)}"
    if card.personality:
        card_block += f"\n性格：{card.personality}"
    parts.append(card_block)
    if state.scenario.strip():
        parts.append(f"【战役场景】\n{state.scenario.strip()}")
    if state.summary.strip():
        parts.append(f"【剧情摘要】\n{state.summary.strip()}")
    others = _characters_brief(state, exclude=card.name)
    if others:
        parts.append(f"【其他角色（他们不是你）】\n{others}")
    examples = _mes_examples(card, user_name)
    if examples:
        parts.append(f"【发言示例】\n{examples}")

    user_content = _history_text(_recent_messages(state))
    if card.depth_prompt.strip():
        user_content += f"\n\n【{card.name} 角色注】{_substitute(card.depth_prompt.strip(), card.name, user_name)}"
    if card.post_history_instructions.strip():
        user_content += f"\n\n【史后指令】{card.post_history_instructions.strip()}"
    # 防串戏 nudge（借鉴 SillyTavern 群聊 group nudge）
    user_content += (
        f"\n\n[Write the next reply only as {card.name}] "
        f"仅以「{card.name}」的身份说一段话（台词或行动描述，不超过 150 字），"
        f"不要扮演其他角色，不要写旁白。"
    )
    return [
        {"role": "system", "content": "\n\n".join(parts)},
        {"role": "user", "content": user_content},
    ]


def build_summary_messages(existing_summary: str, messages: List[ChatMessage]) -> List[dict]:
    """组装滚动剧情摘要折叠的 messages。"""
    lines = []
    for msg in messages:
        if msg.kind == "system":
            lines.append(f"【系统】{msg.content}")
        else:
            lines.append(f"{msg.name}：{msg.content}")
    transcript = "\n".join(lines)
    prev = existing_summary.strip() or "（无）"
    return [
        {
            "role": "system",
            "content": (
                "你是 TRPG 记录员。请把「旧剧情摘要」和「新增对话」合并为简洁的中文剧情摘要（不超过 400 字），"
                "保留关键线索、人物状态变化、重要检定结果与当前目标，忽略寒暄与重复描写。"
            ),
        },
        {
            "role": "user",
            "content": f"【旧剧情摘要】\n{prev}\n\n【新增对话】\n{transcript}\n\n请输出合并后的剧情摘要：",
        },
    ]
