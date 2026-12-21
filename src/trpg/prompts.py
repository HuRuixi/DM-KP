"""prompt 组装：借鉴 SillyTavern 的分段骨架（DM 与角色两套）。

DM：主提示 → 世界wiki → 战役场景 → 出场角色 → 玩家角色 → 游戏变量 → 世界规则 → 历史 → 史后指令
角色：主提示 → 世界wiki → 角色卡 → 战役场景 → 其他角色 → 发言示例 → 历史+角色注 → 防串戏 nudge
"""

from typing import List, Optional

from writing_assistant import WorldWiki

from .models import CharacterCard, ChatMessage, SessionState

MAX_HISTORY_CHARS = 4000  # 对话历史窗口（保新弃旧）

DM_SYSTEM_PROMPT = """你是一位资深 TRPG 主持人（DM），主持一场桌面角色扮演游戏。
你的职责：
1. 以生动但克制的笔触叙述世界对玩家行动的回应，营造沉浸感；叙事不超过 400 字。
2. 公正裁决：尊重世界规则与角色设定，不迁就玩家；失败与代价是故事的一部分。
3. 绝不代替玩家角色做决定或发言；可以描写 NPC、环境与后果。
4. 对话历史中出现骰子结果时，以其为判定依据演绎成败（1 与满点要有戏剧化处理）。
5. 叙事后给出确定性状态补丁：仅声明本轮实际发生的变化，无变化则 state_changes 留空。
6. wiki_notes 仅记录产生的新设定或关键事件（新规则、新角色登场、角色死亡/重伤等），无事发生则留空。"""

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
        status_text = f"｜当前状态：{status}" if status else ""
        lines.append(f"- {card.name}{muted_tag}{personality}{status_text}")
    return "\n".join(lines)


def _history_text(messages: List[ChatMessage], max_chars: int = MAX_HISTORY_CHARS) -> str:
    """对话历史（保新弃旧）；system 消息以【系统】标注。"""
    blocks: List[str] = []
    total = 0
    for msg in reversed(messages):
        if msg.kind == "system":
            line = f"【系统】{msg.content}"
        elif msg.kind == "dm":
            line = f"【DM】{msg.content}"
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


def build_dm_messages(state: SessionState) -> List[dict]:
    """组装 DM 本轮旁白的 messages。"""
    parts = [DM_SYSTEM_PROMPT]
    wiki_text = _wiki_digest(state.wiki)
    if wiki_text:
        parts.append(wiki_text)
    if state.scenario.strip():
        parts.append(f"【战役场景】\n{state.scenario.strip()}")
    brief = _characters_brief(state)
    if brief:
        parts.append(f"【出场角色】\n{brief}")
    if state.mode == "扮演" and state.persona.description.strip():
        parts.append(f"【玩家角色 {state.persona.name}】\n{state.persona.description.strip()}")
    if state.variables:
        import json
        parts.append(f"【游戏变量】\n{json.dumps(state.variables, ensure_ascii=False)}")
    rules = state.wiki.world_rules() if state.wiki else []
    if rules:
        parts.append("【世界规则（不可违背）】\n" + "\n".join(f"- {r.description}" for r in rules))

    history = _history_text(state.messages)
    user_content = (
        f"{history}\n\n"
        "【史后指令】输出本轮旁白与状态补丁：先叙事（不超过 400 字），"
        "再给出确定性状态变更；无状态变更则 state_changes 留空，无需记录则 wiki_notes 留空。"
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
    others = _characters_brief(state, exclude=card.name)
    if others:
        parts.append(f"【其他角色（他们不是你）】\n{others}")
    examples = _mes_examples(card, user_name)
    if examples:
        parts.append(f"【发言示例】\n{examples}")

    user_content = _history_text(state.messages)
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
