"""TRPG 会话编排：回合流、发言调度（借鉴 SillyTavern 群聊策略）、wiki 维护节拍。"""

import random
from typing import List, Optional, Tuple

from writing_assistant import DeepSeekClient, WorldWikiAgent

from .character_agent import CharacterAgent
from .dm_agent import DMAgent
from .models import CharacterCard, ChatMessage, Persona, SessionPatch, SessionState


def build_wiki_seed_text(
    title: str,
    scenario: str,
    cards: List[CharacterCard],
    persona: Persona,
) -> str:
    """构造初始 wiki 的种子文本：战役背景 + 角色卡 + 玩家角色。

    开团时经 WorldWikiAgent.generate() 摄入，生成带设定深度的初始 wiki。
    """
    parts = [f"【冒险标题】{title}"]
    if scenario.strip():
        parts.append(f"【战役背景】\n{scenario.strip()}")
    if cards:
        lines = []
        for card in cards:
            line = f"- {card.name}：{card.description or '（无描述）'}"
            if card.personality:
                line += f"｜性格：{card.personality}"
            lines.append(line)
        parts.append("【出场角色】\n" + "\n".join(lines))
    if persona.description.strip():
        parts.append(f"【玩家角色 {persona.name}】\n{persona.description.strip()}")
    return "\n\n".join(parts)


class TRPGSession:
    """一个进行中的 TRPG 会话（内存态；持久化由 TRPGStore 负责）。"""

    MAX_SPEAKERS_PER_ROUND = 3  # 单轮最多发言角色数，防爆炸

    def __init__(
        self,
        state: SessionState,
        client: DeepSeekClient,
        wiki_agent: Optional[WorldWikiAgent] = None,
        rng: Optional[random.Random] = None,
    ):
        self.state = state
        self.client = client
        self.dm = DMAgent(client)
        self.character_agent = CharacterAgent(client)
        self.wiki_agent = wiki_agent  # 增量维护用；为 None 时跳过自动维护
        self.rng = rng or random.Random()

    # ------------------------------------------------------------------ #
    #  消息
    # ------------------------------------------------------------------ #
    def _append(self, name: str, kind: str, content: str) -> ChatMessage:
        msg = ChatMessage(name=name, kind=kind, content=content)
        self.state.messages.append(msg)
        return msg

    def add_system_note(self, content: str) -> ChatMessage:
        """添加系统消息（检定结果、状态变更通知），DM 下轮可见。"""
        return self._append("系统", "system", content)

    # ------------------------------------------------------------------ #
    #  回合流
    # ------------------------------------------------------------------ #
    def user_say(self, text: str) -> List[ChatMessage]:
        """玩家发言/行动 → DM 旁白 → 调度角色发言，返回本轮新增消息。"""
        speaker = self.state.persona.name if self.state.mode == "扮演" else "导演"
        new_msgs = [self._append(speaker, "user", text)]
        patch = self.dm.narrate(self.state)
        new_msgs += self._apply_dm_patch(patch)
        new_msgs += self._run_characters()
        self._end_round()
        return new_msgs

    def dm_continue(self) -> List[ChatMessage]:
        """无玩家输入时 DM 继续推进（导演模式主驱动）。"""
        patch = self.dm.narrate(self.state)
        new_msgs = self._apply_dm_patch(patch)
        new_msgs += self._run_characters()
        self._end_round()
        return new_msgs

    def character_speak(self, name: str) -> Optional[ChatMessage]:
        """manual：指定某角色立即发言。"""
        card = self._find_card(name)
        if card is None:
            return None
        text = self.character_agent.act(self.state, card)
        return self._append(name, "character", text)

    def regenerate_last(self) -> List[ChatMessage]:
        """重说上一条：删除末尾的 DM/角色消息后按类型重生成。"""
        if not self.state.messages:
            return []
        last = self.state.messages[-1]
        if last.kind == "dm":
            self.state.messages.pop()
            patch = self.dm.narrate(self.state)
            return self._apply_dm_patch(patch)
        if last.kind == "character":
            self.state.messages.pop()
            msg = self.character_speak(last.name)
            return [msg] if msg else []
        return []

    # ------------------------------------------------------------------ #
    #  DM 补丁应用
    # ------------------------------------------------------------------ #
    def _apply_dm_patch(self, patch: SessionPatch) -> List[ChatMessage]:
        """应用 DM 旁白与状态补丁（确定性写入 variables）。"""
        msgs = [self._append("DM", "dm", patch.narration)]
        applied = self._apply_state_patches(patch)
        if applied:
            msgs.append(self._append("系统", "system", "状态变更：" + "；".join(applied)))
        if patch.wiki_notes.strip():
            self.state.pending_wiki_notes.append(patch.wiki_notes.strip())
        return msgs

    def _apply_state_patches(self, patch: SessionPatch) -> List[str]:
        """把状态补丁确定性写入 variables：field==variable 时写 variables[target]，
        其余写 variables[field][target]。返回已应用项的描述列表。"""
        applied: List[str] = []
        for change in patch.state_changes:
            if not change.target.strip() or not change.field.strip():
                continue
            if change.field == "variable":
                self.state.variables[change.target] = change.value
            else:
                slot = self.state.variables.setdefault(change.field, {})
                slot[change.target] = change.value
            applied.append(f"{change.target}.{change.field}={change.value}")
        return applied

    # ------------------------------------------------------------------ #
    #  发言调度（借鉴 SillyTavern 群聊四策略，取其三 + manual）
    # ------------------------------------------------------------------ #
    def _find_card(self, name: str) -> Optional[CharacterCard]:
        for card in self.state.characters:
            if card.name == name:
                return card
        return None

    def _run_characters(self) -> List[ChatMessage]:
        msgs = []
        for card in self._schedule():
            text = self.character_agent.act(self.state, card)
            msgs.append(self._append(card.name, "character", text))
        return msgs

    def _schedule(self) -> List[CharacterCard]:
        """决定本轮发言的角色列表。"""
        active = [c for c in self.state.characters if c.name not in self.state.muted]
        if not active:
            return []
        strategy = self.state.speaker_strategy

        if strategy == "list":
            # 全员按列表顺序各说一次
            return active[: self.MAX_SPEAKERS_PER_ROUND]

        if strategy == "pooled":
            # 圆桌轮转：优先最近未发言者
            recent = {
                m.name for m in self.state.messages[-len(active):]
                if m.kind == "character"
            }
            pool = [c for c in active if c.name not in recent] or active
            return [self.rng.choice(pool)]

        # natural：点名（最近消息文本含角色名）> talkativeness 掷骰 > 兜底随机 1 人
        last_text = " ".join(m.content for m in self.state.messages[-3:])
        speakers = [c for c in active if c.name and c.name in last_text]
        for c in active:
            if c not in speakers and self.rng.random() < c.talkativeness:
                speakers.append(c)
        if not speakers:
            speakers = [self.rng.choice(active)]
        return speakers[: self.MAX_SPEAKERS_PER_ROUND]

    # ------------------------------------------------------------------ #
    #  wiki 维护节拍
    # ------------------------------------------------------------------ #
    def _end_round(self) -> None:
        self.state.round += 1
        interval = max(1, self.state.wiki_maintain_interval)
        if (
            self.wiki_agent is not None
            and self.state.wiki is not None
            and self.state.round % interval == 0
        ):
            self.maintain_wiki()

    def maintain_wiki(self) -> Tuple[int, int]:
        """把最近对话与暂存 DM 笔记增量维护进 wiki，返回 (更新页数, 删除页数)。"""
        if self.wiki_agent is None or self.state.wiki is None:
            return 0, 0
        recent = self._recent_text(max_msgs=12)
        notes = "\n".join(f"- {n}" for n in self.state.pending_wiki_notes)
        text = recent + (f"\n\nDM 记录：\n{notes}" if notes else "")
        if not text.strip():
            return 0, 0
        self.state.wiki, changed, deleted = self.wiki_agent.update_from_text(
            self.state.wiki, text
        )
        self.state.pending_wiki_notes = []
        return len(changed), len(deleted)

    def _recent_text(self, max_msgs: int = 12) -> str:
        lines = []
        for msg in self.state.messages[-max_msgs:]:
            if msg.kind == "system":
                continue
            lines.append(f"{msg.name}：{msg.content}")
        return "\n".join(lines)
