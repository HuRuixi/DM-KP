"""同伴发言调度器（修复冷却窗口、严格在场判定、否定点名排除与 OOC 静默）。"""

import random
import re
from typing import List, Optional

from ..models import CharacterCard, SessionState
from .interfaces import CompanionScheduler, ParsedPlayerInput

# 表明角色处于不在场/无法行动/无法发言的状态关键词
_ABSENT_STATUS_RE = re.compile(r"不在场|离队|留守|失踪|昏迷|晕倒|沉睡|被俘|关押|分头行动")
_ABSENT_PRESENCE_VALS = {"false", "no", "0", "away", "absent", "不在场", "离队", "缺席", "外出", "留守", "分头", "离开"}

# 点名前/后否定与缺席语境（避免“凯特不在场”“别让凯特听见”误触发该角色发言）
_NEGATED_BEFORE_RE = re.compile(
    r"(?:别让|不要让|不能让|不让|别叫|不要叫|别告诉|不要告诉|没告诉|没叫|没带|撇下|避开|躲开|瞒着|背着|趁着|趁)\s*$"
)
_NEGATED_AFTER_RE = re.compile(
    r"^\s*(?:不在场|不在这|不在此|没在|没来|还没来|未到|未在|缺席|离队|留守|失踪|昏迷|晕倒|沉睡|被俘|关押|不在|离开|走了|去别处|去了别处|睡着)"
)
_LEFT_BEHIND_BEFORE_RE = re.compile(r"(?:把|将|让)\s*$")
_LEFT_BEHIND_AFTER_RE = re.compile(r"^\s*(?:留在|留于|关在|锁在|放在|丢在|支开)")


def _is_dead_card(state: SessionState, card: CharacterCard) -> bool:
    status_map = state.variables.get("status", {})
    if isinstance(status_map, dict) and "死亡" in str(status_map.get(card.name, "")):
        return True
    if card.sheet is not None and any("死亡" in c for c in card.sheet.conditions):
        return True
    return False


def is_character_present(state: SessionState, card: CharacterCard) -> bool:
    """判定同伴当前是否在场且可参与交互/听见当前场景对话（DEF-001）。"""
    if _is_dead_card(state, card):
        return False

    name = card.name
    # 1. presence 显式在场映射
    presence_map = state.variables.get("presence")
    if isinstance(presence_map, dict) and name in presence_map:
        val = presence_map[name]
        if isinstance(val, bool) and not val:
            return False
        if isinstance(val, (int, float)) and val == 0:
            return False
        val_s = str(val).strip().lower()
        if val_s in _ABSENT_PRESENCE_VALS or any(k in val_s for k in ("不在场", "离队", "缺席", "外出", "留守", "分头")):
            return False

    # 2. location 映射与当前场景地点不一致
    loc_map = state.variables.get("location")
    scene_loc = (state.scene.location or "").strip()
    if isinstance(loc_map, dict) and name in loc_map and scene_loc:
        char_loc = str(loc_map[name] or "").strip()
        if char_loc and char_loc not in scene_loc and scene_loc not in char_loc:
            return False

    # 3. status 变量与角色表 conditions 中的离队/失能状态
    status_map = state.variables.get("status")
    if isinstance(status_map, dict) and name in status_map:
        if _ABSENT_STATUS_RE.search(str(status_map[name] or "")):
            return False
    if card.sheet is not None and any(_ABSENT_STATUS_RE.search(c) for c in card.sheet.conditions):
        return False

    return True


def _latest_turn_mention_text(state: SessionState) -> str:
    """仅抽取最近 1 条非 OOC 玩家消息 + 最近 1 条非 OOC DM 消息用于点名检测（绝不扫描同伴发言）。"""
    parts: List[str] = []
    last_user = ""
    last_dm = ""
    for msg in reversed(state.messages):
        if msg.meta.get("ooc"):
            continue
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


def _name_variants(card: CharacterCard) -> List[str]:
    names: List[str] = []
    if card.name and card.name.strip():
        names.append(card.name.strip())
    for alias in card.aliases:
        cleaned = (alias or "").strip()
        if cleaned and len(cleaned) >= 2 and cleaned not in names:
            names.append(cleaned)
    return names


def _occurrence_is_negated(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 8) : start]
    after = text[end : min(len(text), end + 10)]
    if _NEGATED_AFTER_RE.search(after):
        return True
    if _NEGATED_BEFORE_RE.search(before):
        return True
    if _LEFT_BEHIND_BEFORE_RE.search(before) and _LEFT_BEHIND_AFTER_RE.search(after):
        return True
    return False


def _is_negated_or_absent_mention(card: CharacterCard, text: str) -> bool:
    """若文本中提到了该角色，但每次提及都处于否定/缺席/避开语境，则返回 True。"""
    if not text:
        return False
    found_any = False
    for name in _name_variants(card):
        idx = 0
        while True:
            pos = text.find(name, idx)
            if pos < 0:
                break
            found_any = True
            if not _occurrence_is_negated(text, pos, pos + len(name)):
                return False
            idx = pos + len(name)
    return found_any


def _is_mentioned(card: CharacterCard, text: str) -> bool:
    """检测角色是否被正向点名（排除“不在场/没来/别让听见/留在旅馆”等否定提及）。"""
    if not text:
        return False
    for name in _name_variants(card):
        idx = 0
        while True:
            pos = text.find(name, idx)
            if pos < 0:
                break
            if not _occurrence_is_negated(text, pos, pos + len(name)):
                return True
            idx = pos + len(name)
    return False


def _spoke_recently(
    state: SessionState,
    char_name: str,
    window: int = 4,
    cooldown_rounds: int = 1,
) -> bool:
    """判断该角色在当前回合之前的 cooldown_rounds 轮内是否刚发过言（BUG-005 修复）。

    会先过滤 system 与 OOC 消息，并跳过尾部当前回合的 user/dm 消息，
    避免当前回合的 user+dm pair 挤占冷却窗口。
    """
    if cooldown_rounds <= 0:
        return False
    non_sys = [m for m in state.messages if m.kind != "system" and not m.meta.get("ooc")]
    end = len(non_sys)
    # 仅剥离尾部当前回合的 dm + user（最多各 1 条），避免误吞上一回合边界
    if end > 0 and non_sys[end - 1].kind == "dm":
        end -= 1
    if end > 0 and non_sys[end - 1].kind == "user":
        end -= 1
    prior = non_sys[:end]
    if not prior:
        return False

    max_scan = max(window, 4) * cooldown_rounds
    user_boundaries = 0
    dm_boundaries = 0
    scanned = 0
    for msg in reversed(prior):
        if msg.kind == "character" and msg.name == char_name:
            return True
        scanned += 1
        if msg.kind == "user":
            user_boundaries += 1
            if user_boundaries >= cooldown_rounds:
                break
        elif msg.kind == "dm" and user_boundaries == 0:
            dm_boundaries += 1
            # 无 user 消息的导演模式兜底：以 dm 消息作为轮次边界
            if dm_boundaries >= cooldown_rounds and not any(m.kind == "user" for m in prior):
                break
        if scanned >= max_scan:
            break
    return False


class DefaultCompanionScheduler(CompanionScheduler):
    """自然同伴调度器：在场校验 + 正向点名优先 + 跨回合冷却 + 无强制兜底。"""

    MAX_SPEAKERS_PER_ROUND = 3
    upgrade_hint = "当前为点名+积极性+冷却概率调度；可升级为 LLM 发言意愿打分调度器。"

    def select_speakers(
        self,
        state: SessionState,
        rng: random.Random,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> List[CharacterCard]:
        # 场外修正/OOC/只读提问期间，同伴保持静默以免打岔
        if parsed_input is not None and parsed_input.intent in ("correction", "ooc", "ooc_query"):
            return []

        active = [
            c
            for c in state.characters
            if c.name not in state.muted and is_character_present(state, c)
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
                if prob < 1.0 and _spoke_recently(state, solo.name, cooldown_rounds=1):
                    prob *= 0.5
                return [solo] if prob > 0 and rng.random() < prob else []

            char_history = [
                m.name
                for m in state.messages
                if m.kind == "character" and not m.meta.get("ooc")
            ]
            recent = set(char_history[-max(1, len(active) - 1) :])
            pool = [c for c in active if c.name not in recent] or active
            return [rng.choice(pool)]

        # natural：仅扫描最新玩家与 DM 消息的正向点名 > 积极性掷骰（带跨回合冷却） > 允许自然静默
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
            # 若上一回合刚发过言且非 100% 强制发言设置，适当降温避免单人刷屏
            if prob < 1.0 and _spoke_recently(state, c.name, cooldown_rounds=1):
                prob *= 0.5
            if rng.random() < prob:
                speakers.append(c)

        return speakers[: self.MAX_SPEAKERS_PER_ROUND]
