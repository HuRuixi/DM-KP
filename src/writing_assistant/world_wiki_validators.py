"""基于世界wiki的符号逻辑校验器。

包含两个校验器：
1. WorldWikiRuleValidator  — 基于 wiki 规则页进行语义匹配 + LLM 辅助校验
2. SettingConsistencyValidator — 检查生成文本与 wiki 设定的一致性
"""

import re
from typing import List, Optional

from .knowledge_graph import StoryKnowledgeGraph
from .llm_client import DeepSeekClient
from .models import Violation
from .validators import (
    FORBIDDEN_SIGNALS,
    RESTRICTED_SIGNALS,
    BaseValidator,
    extract_rule_keywords,
)
from .world_wiki import WorldWiki


# ------------------------------------------------------------------ #
#  WorldWikiRuleValidator
# ------------------------------------------------------------------ #

class WorldWikiRuleValidator(BaseValidator):
    """通用世界规则校验器：基于世界wiki规则页进行校验。

    采用两层策略：
    1. 关键词匹配：从规则描述中提取禁止/限制关键词，检查事件描述是否触发
    2. LLM 辅助校验：当关键词匹配命中时，调用 LLM 确认是否确实违规（减少误报）
    """

    def __init__(self, world_wiki: WorldWiki, client: Optional[DeepSeekClient] = None):
        self.world_wiki = world_wiki
        self.client = client
        self._all_rules = world_wiki.world_rules()
        # 预计算每条规则的匹配信息（构造期一次，避免事件×规则内层重复计算）
        self._rule_keywords: List[tuple] = []      # (rule, keywords)
        self._rule_core_words: dict = {}           # id(rule) -> 短规则核心词
        self._rule_has_forbidden: dict = {}        # id(rule) -> 是否含禁止信号
        for rule in self._all_rules:
            self._rule_has_forbidden[id(rule)] = any(
                sig in rule.description for sig in FORBIDDEN_SIGNALS
            )
            kws = extract_rule_keywords(rule.description, FORBIDDEN_SIGNALS + RESTRICTED_SIGNALS)
            if kws:
                self._rule_keywords.append((rule, kws))
            elif len(rule.description) < 15:
                self._rule_core_words[id(rule)] = [
                    w for w in re.split(r'[，。、的了\s]+', rule.description) if len(w) >= 2
                ]

    def validate(self, kg: StoryKnowledgeGraph) -> List[Violation]:
        violations: List[Violation] = []

        all_rules = self._all_rules
        if not all_rules:
            return violations

        candidates: List[tuple] = []  # (rule, event, matched_kw)

        for event in kg.events:
            desc = event.description
            if not desc:
                continue

            # 第一层：关键词匹配，收集候选交由批量确认
            for rule, keywords in self._rule_keywords:
                if not self._rule_has_forbidden[id(rule)]:
                    continue
                matched_kw = next((kw for kw in keywords if kw in desc), None)
                if matched_kw:
                    candidates.append((rule, event, matched_kw))

            # 第二层：对没提取到关键词的短规则，做全文包含检查（直接报，无需 LLM）
            for rule in all_rules:
                core_words = self._rule_core_words.get(id(rule))
                if not core_words or not self._rule_has_forbidden[id(rule)]:
                    continue
                if any(w in desc for w in core_words):
                    violations.append(Violation(
                        type="世界wiki规则冲突",
                        description=f"事件「{desc[:60]}」可能违反世界wiki规则：{rule.description}",
                        severity="严重",
                        suggestion=f"请修改事件以符合规则：{rule.description}",
                        related_entities=event.participants,
                    ))

        # 批量 LLM 确认候选（无 client 时全部确认），减少 API 调用次数
        for (rule, event, matched_kw), confirmed in zip(candidates, self._batch_confirm(candidates)):
            if confirmed:
                violations.append(Violation(
                    type="世界wiki规则冲突",
                    description=(
                        f"事件「{event.description[:60]}」可能违反世界wiki规则："
                        f"「{rule.description}」（命中关键词：{matched_kw}）"
                    ),
                    severity="严重",
                    suggestion=f"请修改事件以符合规则：{rule.description}",
                    related_entities=event.participants,
                ))

        return violations

    def _batch_confirm(self, candidates: List[tuple]) -> List[bool]:
        """批量调用 LLM 确认候选违规；无 client 或出错时默认全部确认。"""
        if not candidates:
            return []
        if not self.client:
            return [True] * len(candidates)

        lines = []
        for i, (rule, event, _) in enumerate(candidates):
            participants = ", ".join(event.participants) if event.participants else "无"
            lines.append(
                f"[{i}] 规则：{rule.description}\n"
                f"事件：{event.description}\n"
                f"参与者：{participants}"
            )
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一位规则校验专家。请判断以下每个事件是否违反了对应的规则。"
                    '只输出 JSON 列表，每个元素形如 {"i": 序号, "violation": true/false}，不要解释。'
                ),
            },
            {"role": "user", "content": "\n\n".join(lines) + "\n\n请输出判断结果。"},
        ]
        try:
            raw = self.client.chat_completion_json(messages=messages, temperature=0.1)
            items = raw if isinstance(raw, list) else (
                raw.get("results", []) if isinstance(raw, dict) else []
            )
            results = {}
            for item in items:
                if isinstance(item, dict) and "i" in item:
                    results[int(item["i"])] = bool(item.get("violation", True))
            return [results.get(i, True) for i in range(len(candidates))]
        except Exception:
            return [True] * len(candidates)


# ------------------------------------------------------------------ #
#  SettingConsistencyValidator
# ------------------------------------------------------------------ #

class SettingConsistencyValidator(BaseValidator):
    """设定一致性校验器：检查生成文本与世界wiki设定的冲突。

    检查项：
    - 事件参与者是否都在 wiki 角色页中定义
    - 事件地点是否在 wiki 地点页中定义
    """

    def __init__(self, world_wiki: WorldWiki):
        self.world_wiki = world_wiki
        characters = world_wiki.characters()
        # 构建查找索引
        self._character_names: set = set()
        self._character_aliases: set = set()
        for c in characters:
            self._character_names.add(c.name)
            for alias in c.aliases:
                self._character_aliases.add(alias)
        self._location_names: set = {l.name for l in world_wiki.locations()}

    def validate(self, kg: StoryKnowledgeGraph) -> List[Violation]:
        violations: List[Violation] = []

        # 如果 wiki 没有角色和地点，跳过
        if not self._character_names and not self._location_names:
            return violations

        # 同一未定义角色/地点只报一次，避免逐事件刷屏
        reported: set = set()

        for event in kg.events:
            # 检查参与者是否在 wiki 中定义
            for participant in event.participants:
                if (
                    participant not in self._character_names
                    and participant not in self._character_aliases
                    and ("角色未定义", participant) not in reported
                ):
                    reported.add(("角色未定义", participant))
                    # 参与者不在 wiki 中，可能是新角色，仅做轻微提醒
                    violations.append(Violation(
                        type="角色未定义",
                        description=(
                            f"事件「{event.description[:60]}」中角色「{participant}"
                            f"」未在世界wiki中定义。"
                        ),
                        severity="轻微",
                        suggestion=f"如果「{participant}」是新角色，请考虑为其建立角色页。",
                        related_entities=[participant],
                    ))

            # 检查地点是否在 wiki 中定义
            if (
                event.location
                and event.location not in self._location_names
                and ("地点未定义", event.location) not in reported
            ):
                reported.add(("地点未定义", event.location))
                violations.append(Violation(
                    type="地点未定义",
                    description=(
                        f"事件「{event.description[:60]}」中地点「{event.location}"
                        f"」未在世界wiki中定义。"
                    ),
                    severity="轻微",
                    suggestion=f"如果「{event.location}」是新地点，请考虑为其建立地点页。",
                    related_entities=[event.location],
                ))

        return violations
