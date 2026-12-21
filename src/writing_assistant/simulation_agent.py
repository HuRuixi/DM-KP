"""世界推演模块。

以世界wiki规则为逻辑公理、知识图谱为系统初始状态，LLM 逐拍提议候选场景节拍，
符号校验与戏剧性评分双重剪枝（束搜索），输出演化轨迹供 PlotAgent 参考。
"""

from dataclasses import dataclass, field
from typing import List, Optional, Set, Tuple

from .agents import build_injection, build_knowledge_graph
from .knowledge_graph import StoryKnowledgeGraph
from .llm_client import DeepSeekClient
from .models import (
    ResearchBrief,
    SceneBeat,
    SceneBeatProposal,
    SimulationResult,
    StateChange,
    Violation,
)
from .validators import ValidatorPipeline, make_validator_pipeline


SIMULATION_SYSTEM_PROMPT = """你是一台严谨的世界推演引擎。给定故事世界的当前状态（人物及其状态、能力、目标，世界观规则）与已发生的节拍历史，
你的任务是推演下一拍可能发生的场景，输出 {n} 个互不相同、各具戏剧张力的候选节拍。
要求：
1. 每个候选节拍必须承接当前状态与上一节拍，由在场人物的目标与能力驱动，不得凭空引入新人物或新设定。
2. 严格遵守世界观规则；死亡、失踪的人物不得出场行动。
3. 每个候选节拍附带确定性状态补丁（state_changes）：仅声明本拍实际造成的变更（人物状态/能力/目标），无变更则留空。
4. 为每个候选自评戏剧性分数（1-10）：冲突强度、目标推进、意外性与代价感越高分越高。
5. 候选之间应有实质差异（不同人物主导、不同冲突方向），不要换皮重复。
6. 事件描述限 1-2 句，聚焦动作与冲突，不写文学化细节。"""


@dataclass
class _WorldLine:
    """单条推演世界线的内部状态。"""

    kg: StoryKnowledgeGraph
    beats: List[SceneBeat] = field(default_factory=list)
    score: float = 0.0
    violations: Set[Tuple[str, str]] = field(default_factory=set)  # 已存在违规签名基线


def apply_state_changes(
    kg: StoryKnowledgeGraph,
    changes: List[StateChange],
) -> StoryKnowledgeGraph:
    """将状态补丁确定性应用到 KG（原地修改并返回）。未知人物的补丁容错跳过。"""
    for change in changes:
        char = kg.get_character(change.character)
        if char is None:
            continue
        if change.change_type == "set_status":
            if change.value in ("存活", "死亡", "失踪", "未知"):
                char.status = change.value
        elif change.change_type == "add_ability":
            if change.value and change.value not in char.abilities:
                char.abilities.append(change.value)
        elif change.change_type == "remove_ability":
            char.abilities = [a for a in char.abilities if a != change.value]
        elif change.change_type == "add_goal":
            if change.value and change.value not in char.goals:
                char.goals.append(change.value)
        elif change.change_type == "remove_goal":
            char.goals = [g for g in char.goals if g != change.value]
    return kg


class WorldSimulationAgent:
    """世界推演 Agent：规则为公理、KG 为初始状态的束搜索节拍推演。"""

    def __init__(
        self,
        client: DeepSeekClient,
        world_wiki=None,
        validator: Optional[ValidatorPipeline] = None,
        max_chars: int = 3000,
    ):
        self.client = client
        self.world_wiki = world_wiki
        # 推演校验不传 client：关键词命中即确认，避免每个候选节拍一次 LLM 确认调用
        self.validator = validator or make_validator_pipeline(world_wiki=world_wiki, client=None)
        self.max_chars = max_chars  # 构建初始 KG 的上下文窗口

    def _summarize_state(self, kg: StoryKnowledgeGraph, beats: List[SceneBeat]) -> str:
        """把世界状态与节拍历史压缩为注入 prompt 的摘要文本。"""
        lines = []
        if kg.rules:
            lines.append("世界观规则：")
            lines += [f"- {r.description}" for r in kg.rules]
        if kg.characters:
            lines.append("人物状态：")
            for c in kg.characters.values():
                goals = "、".join(c.goals) or "无明确目标"
                abilities = "、".join(c.abilities) or "无特殊能力"
                lines.append(f"- {c.name}（{c.species}，{c.status}）｜能力：{abilities}｜目标：{goals}")
        if beats:
            lines.append("已发生的节拍：")
            for i, b in enumerate(beats, 1):
                lines.append(f"- 第{i}拍：{b.event.description}")
        else:
            lines.append("（尚无节拍，从当前世界状态开始推演第一拍）")
        return "\n".join(lines)

    def _propose(
        self,
        line: _WorldLine,
        n: int,
        context_section: str,
    ) -> List[SceneBeat]:
        """对一条世界线提议 n 个候选节拍（单次 LLM 调用）。"""
        state_summary = self._summarize_state(line.kg, line.beats)
        messages = [
            {"role": "system", "content": SIMULATION_SYSTEM_PROMPT.format(n=n)},
            {
                "role": "user",
                "content": f"{context_section}当前世界状态：\n{state_summary}\n\n请输出 {n} 个候选节拍。",
            },
        ]
        try:
            proposal = self.client.structured_output(messages, SceneBeatProposal, temperature=0.8)
        except Exception:
            return []
        return [b for b in proposal.beats if b.event.description.strip()][:n]

    @staticmethod
    def _violation_signatures(violations: List[Violation]) -> Set[Tuple[str, str]]:
        return {(v.type, v.description) for v in violations}

    def _passes(
        self,
        line: _WorldLine,
        beat: SceneBeat,
    ) -> Tuple[bool, List[Violation], StoryKnowledgeGraph]:
        """符号剪枝：候选节拍并入临时 KG 校验。

        Returns:
            (是否通过, 相对基线的新增违规, 试算 KG——幸存者可复用，免二次克隆)。
        """
        trial = line.kg.clone()
        trial.add_event(beat.event)
        apply_state_changes(trial, beat.state_changes)
        violations = self.validator.validate(trial)
        new = [v for v in violations if (v.type, v.description) not in line.violations]
        severe = [v for v in new if v.severity == "严重"]
        return (not severe), new, trial

    def run(
        self,
        context: str,
        research_brief: Optional[ResearchBrief] = None,
        user_background: str = "",
        reference: str = "",
        style: str = "",
        depth: int = 3,
        branching: int = 3,
        beam: int = 2,
    ) -> SimulationResult:
        """运行束搜索推演，返回终选世界线的节拍轨迹。

        Args:
            context: 原文上下文（用于构建初始 KG，超出 max_chars 取末尾窗口）。
            research_brief: 可选调研简报，作为推演参考知识。
            user_background: 用户补充的背景说明。
            reference: 同人模式参考作品上下文。
            style: 二重身写作风格上下文。
            depth: 推演步数（每步一个场景节拍）。
            branching: 每条世界线每步提议的候选数。
            beam: 束宽，每步全局保留的世界线数。
        """
        depth = max(1, depth)
        branching = max(1, branching)
        beam = max(1, beam)

        # 初始状态：以当前世界情况为系统初始条件
        ctx = context if len(context) <= self.max_chars else context[-self.max_chars:]
        base_kg = build_knowledge_graph(self.client, ctx, self.world_wiki)
        base_violations = self._violation_signatures(self.validator.validate(base_kg))

        # 上下文注入段：概况 → reference → style → 调研简报 → 用户背景
        context_section = ""
        if self.world_wiki is not None:
            overview = self.world_wiki.overview_page()
            if overview and overview.content.strip():
                context_section += f"【世界概况】\n{overview.content.strip()}\n\n"
        context_section += build_injection(reference=reference, style=style)
        if research_brief and research_brief.facts:
            facts_text = "\n".join(f"- {f}" for f in research_brief.facts)
            context_section += f"【调研简报】\n{facts_text}\n\n"
        if user_background:
            context_section += f"【用户背景说明】\n{user_background}\n\n"

        lines = [_WorldLine(kg=base_kg, violations=base_violations)]
        explored = 1
        pruned = 0

        for _step in range(depth):
            next_lines: List[_WorldLine] = []
            for line in lines:
                candidates = self._propose(line, branching, context_section)
                survivors: List[Tuple[SceneBeat, List[Violation], StoryKnowledgeGraph]] = []
                fallback: Optional[Tuple[SceneBeat, List[Violation], StoryKnowledgeGraph, int]] = None
                for beat in candidates:
                    ok, new_violations, trial = self._passes(line, beat)
                    if ok:
                        survivors.append((beat, new_violations, trial))
                    else:
                        pruned += 1
                        severe_count = sum(1 for v in new_violations if v.severity == "严重")
                        if fallback is None or severe_count < fallback[3]:
                            fallback = (beat, new_violations, trial, severe_count)
                if not survivors and fallback is not None:
                    # 全灭回退：保留违规最少的一条，避免推演死锁
                    survivors = [(fallback[0], fallback[1], fallback[2])]
                # 束剪枝：按戏剧性评分降序
                survivors.sort(key=lambda x: x[0].dramatic_score, reverse=True)
                pruned += max(0, len(survivors) - beam)
                for beat, new_violations, trial_kg in survivors[:beam]:
                    # 复用试算 KG（已含本拍事件与状态补丁），免二次克隆
                    vio_sigs = line.violations | self._violation_signatures(new_violations)
                    next_lines.append(_WorldLine(
                        kg=trial_kg,
                        beats=line.beats + [beat],
                        score=line.score + beat.dramatic_score,
                        violations=vio_sigs,
                    ))
                    explored += 1
            if not next_lines:
                break
            # 全局束剪枝：只保留评分最高的 beam 条世界线
            next_lines.sort(key=lambda l: l.score, reverse=True)
            pruned += max(0, len(next_lines) - beam)
            lines = next_lines[:beam]

        best = max(lines, key=lambda l: l.score) if lines else None
        return SimulationResult(
            beats=best.beats if best else [],
            depth=len(best.beats) if best else 0,
            lines_explored=explored,
            lines_pruned=pruned,
        )
