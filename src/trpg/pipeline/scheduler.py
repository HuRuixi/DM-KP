"""同伴发言调度器（移除单同伴强制兜底，增加冷却与 OOC 静默）。"""

import random
from typing import List, Optional

from ..models import CharacterCard, SessionState
from .interfaces import CompanionScheduler, ParsedPlayerInput


def _is_dead_card(state: SessionState, card: CharacterCard) -> bool:
    status_map = state.variables.get("status", {})
    if isinstance(status_map, dict) and "死亡" in str(status_map.get(card.name, "")):
        return True
    if card.sheet is not None and any("死亡" in c for c in card.sheet.conditions):
        return True
    return False


def _latest_turn_mention_text(state: SessionState) -> str:
    """仅抽取最近 1 条玩家消息 + 最近 1 条 DM 消息用于点名检测（绝不扫描同伴自己的发言）。"""
    parts: List[str] = []
    last_user = ""
    last_dm = ""
    for msg in reversed(state.messages):
        if msg.kind == "user" and not last_user:
            last_user = msg.content
        elif msg.kind == "dm" and not last_dm:
            last_dm = msg.content
        if last_user and last_dm:
            break
    if last_user:
        parts.append(last_user)
    if last_dm:
        parts.append(last_dm)
    return "\n".join(parts)


def _is_mentioned(card: CharacterCard, text: str) -> bool:
    if not text:
        return False
    if card.name and card.name in text:
        return True
    for alias in card.aliases:
        cleaned = (alias or "").strip()
        if cleaned and len(cleaned) >= 2 and cleaned in text:
            return True
    return False


def _spoke_recently(state: SessionState, char_name: str, window: int = 2) -> bool:
    """判断该角色在最近 window 条非系统消息中是否刚发过言（用于发言冷却）。"""
    non_sys = [m for m in state.messages if m.kind != "system"][-window:]
    return any(m.kind == "character" and m.name == char_name for m in non_sys)


class DefaultCompanionScheduler(CompanionScheduler):
    """自然同伴调度器：点名优先、积极性掷骰 + 连麦冷却、无强制兜底（允许自然静默）。"""

    MAX_SPEAKERS_PER_ROUND = 3
    upgrade_hint = "当前为点名+积极性+冷却概率调度；可升级为 LLM 发言意愿打分调度器。"

    def select_speakers(
        self,
        state: SessionState,
        rng: random.Random,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> List[CharacterCard]:
        # 场外修正/OOC 指令期间，同伴保持静默以免打岔
        if parsed_input is not None and parsed_input.intent in ("correction", "ooc"):
            return []

        active = [
            c
            for c in state.characters
            if c.name not in state.muted and not _is_dead_card(state, c)
        ]
        if not active:
            return []

        strategy = state.speaker_strategy

        if strategy == "list":
            return active[: self.MAX_SPEAKERS_PER_ROUND]

        mention_text = _latest_turn_mention_text(state)

        if strategy == "pooled":
            # 仅剩 1 名同伴时，不再强制每回合刷屏，需被点名或通过积极性掷骰
            if len(active) == 1:
                solo = active[0]
                if _is_mentioned(solo, mention_text):
                    return [solo]
                prob = solo.talkativeness
                if prob < 1.0 and _spoke_recently(state, solo.name, window=2):
                    prob *= 0.5
                return [solo] if prob > 0 and rng.random() < prob else []

            recent = {
                m.name
                for m in state.messages[-len(active) :]
                if m.kind == "character"
            }
            pool = [c for c in active if c.name not in recent] or active
            return [rng.choice(pool)]

        # natural：仅扫描最新玩家与 DM 消息的点名 > 积极性掷骰（带冷却） > 无强制兜底（允许静默）
        speakers: List[CharacterCard] = []
        for c in active:
            if _is_mentioned(c, mention_text):
                speakers.append(c)

        for c in active:
            if c in speakers:
                continue
            prob = c.talkativeness
            if prob <= 0.0:
                continue
            # 若刚发过言且非 100% 强制发言设置，适当降温避免单人刷屏
            if prob < 1.0 and _spoke_recently(state, c.name, window=2):
                prob *= 0.5
            if rng.random() < prob:
                speakers.append(c)

        return speakers[: self.MAX_SPEAKERS_PER_ROUND]
