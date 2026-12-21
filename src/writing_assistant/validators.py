"""符号逻辑校验器集合。

基于 StoryKnowledgeGraph 中的事实，使用轻量级规则检查故事一致性。
"""

import re
from abc import ABC, abstractmethod
from typing import List, Optional, Type

from .knowledge_graph import StoryKnowledgeGraph
from .models import Event, Violation


# 自然语言规则中的禁止/限制信号词
FORBIDDEN_SIGNALS = ["禁止", "不可", "无法", "不能", "不允许", "严禁", "绝不会"]
RESTRICTED_SIGNALS = ["必须", "需要", "应当", "应", "限定", "限制"]


def format_violations(violations: List["Violation"]) -> str:
    """把违规列表格式化为修正 prompt 用的反馈文本（全项目统一格式）。"""
    return "\n".join(
        f"- [{v.severity}] {v.type}: {v.description}（建议：{v.suggestion}）"
        for v in violations
    )

# 种族关键词（用于从规则描述提取种族约束）
_SPECIES_KEYWORDS = ["人类", "蚀雾者", "精灵", "矮人", "兽人", "亡灵", "恶魔", "天使", "龙族"]


def extract_rule_keywords(rule_description: str, signals=None) -> List[str]:
    """从规则描述提取关键词：取给定信号词之后的文本（默认禁止信号词）。"""
    if signals is None:
        signals = FORBIDDEN_SIGNALS
    keywords = []
    for signal in signals:
        if signal in rule_description:
            idx = rule_description.index(signal) + len(signal)
            remainder = rule_description[idx:].strip("，。、的了 ")
            if remainder and len(remainder) >= 2:
                keywords.append(remainder)
    return keywords


def _ngram_overlap(a: str, b: str, n: int = 2) -> bool:
    """检查两个字符串是否存在 n-gram 重叠（宽松匹配，容忍修饰副词差异）。"""
    def _ngrams(s: str) -> set:
        s = re.sub(r"[^一-龥a-zA-Z]", "", s)
        return {s[i:i + n] for i in range(len(s) - n + 1)} if len(s) >= n else ({s} if s else set())

    return bool(_ngrams(a) & _ngrams(b))


def _extract_species_constraint(rule_description: str) -> Optional[str]:
    """若规则描述限定某种族，返回该种族名；否则返回 None。"""
    for species in _SPECIES_KEYWORDS:
        if species in rule_description:
            return species
    return None


class BaseValidator(ABC):
    """校验器基类。"""

    @abstractmethod
    def validate(self, kg: StoryKnowledgeGraph) -> List[Violation]:
        """对知识图谱执行校验，返回违规列表。"""
        pass


class CharacterConsistencyValidator(BaseValidator):
    """角色状态一致性校验。

    检查：角色在死亡后是否又出现在后续事件中。
    死亡判定：事件的某条 effects 同时包含死亡关键词与该角色名。
    """

    def validate(self, kg: StoryKnowledgeGraph) -> List[Violation]:
        violations = []
        death_keywords = ["死亡", "死去", "阵亡", "被杀", "离世", "牺牲"]

        # 先标记每个角色的最早死亡时间索引（仅标记本人出现在死亡描述中的角色）
        death_index: dict[str, int] = {}
        for idx, event in enumerate(kg.events):
            for participant in event.participants:
                char = kg.get_character(participant)
                if char is None:
                    continue
                if any(
                    kw in eff and char.name in eff
                    for eff in event.effects
                    for kw in death_keywords
                ):
                    if char.name not in death_index:
                        death_index[char.name] = idx

        # 检查死亡角色后续是否出场（按规范名比对，兼容别名出场）
        for name, d_idx in death_index.items():
            for idx, event in enumerate(kg.events):
                if idx <= d_idx:
                    continue
                for participant in event.participants:
                    char = kg.get_character(participant)
                    if char is not None and char.name == name:
                        violations.append(
                            Violation(
                                type="角色一致性",
                                description=(
                                    f"角色「{name}」在第 {d_idx + 1} 个事件中被标记为死亡，"
                                    f"但又在第 {idx + 1} 个事件中出场。"
                                ),
                                severity="严重",
                                suggestion="请确认该角色确实复活/假死，或删除后续出场情节。",
                                related_entities=[name],
                            )
                        )
                        break
                else:
                    continue
                break

        return violations


class AbilityConsistencyValidator(BaseValidator):
    """能力边界校验：检查角色使用的能力是否超出其声明的能力列表。"""

    def validate(self, kg: StoryKnowledgeGraph) -> List[Violation]:
        violations = []
        ability_keywords = ["使用", "施展", "释放", "调用", "借助"]

        for event in kg.events:
            # 解析 "使用/施展/释放/调用/借助 <能力>" 模式
            for kw in ability_keywords:
                for match in re.finditer(rf"{kw}(.{{2,20}}?)(?:能力|之力|术|技能|力量)", event.description):
                    ability = match.group(1).strip("了的")
                    for participant in event.participants:
                        char = kg.get_character(participant)
                        if char is None:
                            continue
                        if ability and not any(ability in a for a in char.abilities):
                            violations.append(
                                Violation(
                                    type="能力边界",
                                    description=(
                                        f"角色「{participant}」在事件中使用了「{ability}」，"
                                        f"但该能力未在其角色设定中声明。"
                                    ),
                                    severity="中等",
                                    suggestion=f"在人物设定中为「{participant}」添加「{ability}」能力，或修改情节。",
                                    related_entities=[participant],
                                )
                            )

        return violations


class WorldRuleValidator(BaseValidator):
    """世界规则校验：基于 kg.rules 检查事件是否违背禁止类规则。

    通用实现：从每条含禁止信号词的规则提取关键词，用 n-gram 重叠匹配事件描述
    （容忍"直接操控雾气"与"操控雾气"这类修饰副词差异）；若规则限定某种族，
    则仅在参与者种族匹配时报违规。
    """

    def validate(self, kg: StoryKnowledgeGraph) -> List[Violation]:
        violations = []

        for rule in kg.rules:
            keywords = extract_rule_keywords(rule.description)
            if not keywords:
                continue
            species_constraint = _extract_species_constraint(rule.description)

            for event in kg.events:
                desc = event.description
                if not any(_ngram_overlap(kw, desc) for kw in keywords):
                    continue
                for participant in event.participants:
                    char = kg.get_character(participant)
                    if species_constraint and (char is None or char.species != species_constraint):
                        continue
                    violations.append(
                        Violation(
                            type="世界规则冲突",
                            description=(
                                f"事件「{desc[:60]}」可能违反世界规则：{rule.description}"
                            ),
                            severity="严重",
                            suggestion=f"请修改事件以符合规则：{rule.description}",
                            related_entities=event.participants,
                        )
                    )

        return violations


class TimelineValidator(BaseValidator):
    """时间线校验（启发式）。

    检查：同一人物在同一时间标记下出现在多个不同地点。
    未标明时间的事件不参与比对。
    """

    def validate(self, kg: StoryKnowledgeGraph) -> List[Violation]:
        violations = []
        # 按时间标记对事件分组，简单比较同一 time 下同一 participant 的 location
        time_groups: dict[str, List[Event]] = {}
        for event in kg.events:
            if not event.time:
                continue
            time_groups.setdefault(event.time, []).append(event)

        for time_key, events in time_groups.items():
            participant_locations: dict[str, set[str]] = {}
            for event in events:
                if not event.location:
                    continue
                for participant in event.participants:
                    participant_locations.setdefault(participant, set()).add(event.location)
            for participant, locs in participant_locations.items():
                if len(locs) > 1:
                    violations.append(
                        Violation(
                            type="时间线矛盾",
                            description=(
                                f"在「{time_key}」，角色「{participant}"
                                f"」同时出现在多个地点：{', '.join(locs)}。"
                            ),
                            severity="中等",
                            suggestion="明确时间顺序，或说明角色快速移动的原因。",
                            related_entities=[participant],
                        )
                    )

        return violations


class ValidatorPipeline:
    """校验器管道，依次执行所有校验器并汇总结果。

    支持传入 world_wiki 以启用基于世界wiki的校验器。
    """

    DEFAULT_VALIDATORS: List[Type[BaseValidator]] = [
        CharacterConsistencyValidator,
        AbilityConsistencyValidator,
        WorldRuleValidator,
        TimelineValidator,
    ]

    def __init__(
        self,
        validators: Optional[List[BaseValidator]] = None,
        world_wiki=None,
        client=None,
    ):
        if validators is None:
            validators = [v() for v in self.DEFAULT_VALIDATORS]
        # 若提供了世界wiki，追加 wiki 校验器（自定义 validators 时同样生效）
        if world_wiki is not None:
            from .world_wiki_validators import (
                SettingConsistencyValidator,
                WorldWikiRuleValidator,
            )
            validators = list(validators) + [
                WorldWikiRuleValidator(world_wiki, client=client),
                SettingConsistencyValidator(world_wiki),
            ]
        self.validators = validators
        self.world_wiki = world_wiki

    def validate(self, kg: StoryKnowledgeGraph) -> List[Violation]:
        """执行所有校验器并返回汇总违规列表。"""
        violations = []
        for validator in self.validators:
            try:
                violations.extend(validator.validate(kg))
            except Exception as e:
                violations.append(
                    Violation(
                        type="校验器错误",
                        description=f"{validator.__class__.__name__} 执行失败: {str(e)}",
                        severity="轻微",
                        suggestion="请检查输入数据格式。",
                    )
                )
        return violations


def make_validator_pipeline(
    world_wiki=None,
    client=None,
    validators: Optional[List[BaseValidator]] = None,
) -> ValidatorPipeline:
    """统一构造校验管道的工厂函数（各 Agent 构造函数共用）。"""
    return ValidatorPipeline(validators=validators, world_wiki=world_wiki, client=client)
