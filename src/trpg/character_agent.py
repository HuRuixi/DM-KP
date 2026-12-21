"""角色 Agent：以角色卡扮演的 NPC（支持非流式与防串戏流式）。"""

from typing import Any, Iterator, List, Tuple

from writing_assistant import DeepSeekClient

from .models import CharacterCard, SessionState
from .prompts import build_character_messages


def _stop_markers(state: SessionState, self_name: str) -> List[str]:
    names = [c.name for c in state.characters if c.name != self_name]
    names += [state.persona.name, "DM", "KP", "系统"]
    markers: List[str] = []
    for name in names:
        if not name:
            continue
        for marker in (f"\n{name}：", f"\n{name}:", f"\n【{name}】"):
            markers.append(marker)
    return markers


def _truncate_crosstalk(text: str, state: SessionState, self_name: str) -> str:
    """防串戏：输出中若出现其他角色/DM/玩家的名字前缀，从该处截断
    （借鉴 SillyTavern 群聊的 stop-string 思路）。"""
    cut = len(text)
    for marker in _stop_markers(state, self_name):
        idx = text.find(marker)
        if idx != -1:
            cut = min(cut, idx)
    return text[:cut].strip()


def _hold_len_for_markers(text: str, markers: List[str]) -> int:
    hold = 0
    for marker in markers:
        max_check = min(len(text), len(marker) - 1)
        for k in range(max_check, hold, -1):
            if text.endswith(marker[:k]):
                hold = k
                break
    return hold


class CharacterAgent:
    """单角色扮演 Agent。"""

    def __init__(self, client: DeepSeekClient):
        self.client = client

    def act(self, state: SessionState, card: CharacterCard) -> str:
        """以该角色身份产出一段发言（非流式）。"""
        messages = build_character_messages(state, card)
        text = self.client.chat_completion(messages=messages, temperature=0.85)
        return _truncate_crosstalk(text.strip(), state, card.name)

    def act_stream(self, state: SessionState, card: CharacterCard) -> Iterator[Tuple[str, Any]]:
        """以该角色身份流式发言，逐项产出 ("token", str)，末尾产出 ("text", str)。"""
        messages = build_character_messages(state, card)
        markers = _stop_markers(state, card.name)
        buf = ""
        emitted = 0
        stopped = False

        if hasattr(self.client, "chat_completion_stream"):
            source = self.client.chat_completion_stream(messages=messages, temperature=0.85)
        else:
            source = (self.client.chat_completion(messages=messages, temperature=0.85),)

        for chunk in source:
            if not chunk or stopped:
                continue
            buf += chunk
            cut = len(buf)
            hit = False
            for marker in markers:
                idx = buf.find(marker)
                if idx != -1 and idx < cut:
                    cut = idx
                    hit = True
            if hit:
                stopped = True
                if cut > emitted:
                    yield ("token", buf[emitted:cut])
                    emitted = cut
                break
            hold = _hold_len_for_markers(buf, markers)
            safe_end = len(buf) - hold
            if safe_end > emitted:
                yield ("token", buf[emitted:safe_end])
                emitted = safe_end

        if not stopped and emitted < len(buf):
            yield ("token", buf[emitted:])

        final_text = _truncate_crosstalk(buf.strip(), state, card.name)
        yield ("text", final_text)
