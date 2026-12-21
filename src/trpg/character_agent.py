"""角色 Agent：以角色卡扮演的 NPC。"""

from writing_assistant import DeepSeekClient

from .models import CharacterCard, SessionState
from .prompts import build_character_messages


def _truncate_crosstalk(text: str, state: SessionState, self_name: str) -> str:
    """防串戏：输出中若出现其他角色/DM/玩家的名字前缀，从该处截断
    （借鉴 SillyTavern 群聊的 stop-string 思路）。"""
    names = [c.name for c in state.characters if c.name != self_name]
    names += [state.persona.name, "DM", "系统"]
    cut = len(text)
    for name in names:
        if not name:
            continue
        for marker in (f"\n{name}：", f"\n{name}:", f"\n【{name}】"):
            idx = text.find(marker)
            if idx != -1:
                cut = min(cut, idx)
    return text[:cut].strip()


class CharacterAgent:
    """单角色扮演 Agent。"""

    def __init__(self, client: DeepSeekClient):
        self.client = client

    def act(self, state: SessionState, card: CharacterCard) -> str:
        """以该角色身份产出一段发言。"""
        messages = build_character_messages(state, card)
        text = self.client.chat_completion(messages=messages, temperature=0.85)
        return _truncate_crosstalk(text.strip(), state, card.name)
