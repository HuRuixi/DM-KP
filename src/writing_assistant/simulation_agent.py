"""世界推演模块。

以世界wiki规则为逻辑公理、知识图谱为系统初始状态，LLM 逐拍提议候选场景节拍，
符号校验与戏剧性评分双重剪枝（束搜索），输出演化轨迹供 PlotAgent 参考。
"""

from dataclasses import dataclass, field
from typing import List, Optional, Set, Tuple

from .adversary import (
    AdversaryClock,
    AdversaryDynamicsEngine,
    ClockTickEvent,
    CoupledMapAdversaryEngine,
    TurnCouplingSignal,
    seed_adversary_clocks,
)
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
from .pacer import (
    MonteiroBifurcationPacer,
    PhasePacerState,
    PhaseTransitionPacer,
    is_global_pacer_enabled,
)
from .trajectory import (
    DeterministicTakensObserver,
    ObservableSnapshot,
    TrajectoryObserver,
    is_pacing_override_text,
    split_narrative_segments,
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
6. 若当前世界状态存在【幕后反派 / 势力耦合时钟】，可在候选节拍的 adversary_move 中简述对立势力针对本拍局势的幕后反制或暗流演进（限 1 句，必须锚定已存在势力/人物，严禁虚空编造新势力）；若无对立势力则留空。
7. 事件描述限 1-2 句，聚焦动作与冲突，不写文学化细节。"""


@dataclass
class _WorldLine:
    """单条推演世界线的内部状态。"""

    kg: StoryKnowledgeGraph
    beats: List[SceneBeat] = field(default_factory=list)
    score: float = 0.0
    violations: Set[Tuple[str, str]] = field(default_factory=set)  # 已存在违规签名基线
    clocks: List[AdversaryClock] = field(default_factory=list)
    last_ticks: List[ClockTickEvent] = field(default_factory=list)
    snapshots: List[ObservableSnapshot] = field(default_factory=list)
    pacer_state: PhasePacerState = field(default_factory=PhasePacerState)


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
        adversary_engine: Optional[AdversaryDynamicsEngine] = None,
        trajectory_observer: Optional[TrajectoryObserver] = None,
        phase_pacer: Optional[PhaseTransitionPacer] = None,
    ):
        self.client = client
        self.world_wiki = world_wiki
        # 推演校验不传 client：关键词命中即确认，避免每个候选节拍一次 LLM 确认调用
        self.validator = validator or make_validator_pipeline(world_wiki=world_wiki, client=None)
        self.max_chars = max_chars  # 构建初始 KG 的上下文窗口
        self.adversary_engine: AdversaryDynamicsEngine = adversary_engine or CoupledMapAdversaryEngine()
        self.trajectory_observer: TrajectoryObserver = trajectory_observer or DeterministicTakensObserver()
        self.phase_pacer: PhaseTransitionPacer = phase_pacer or MonteiroBifurcationPacer()

    def _summarize_state(
        self,
        kg: StoryKnowledgeGraph,
        beats: List[SceneBeat],
        clocks: Optional[List[AdversaryClock]] = None,
        last_ticks: Optional[List[ClockTickEvent]] = None,
        snapshots: Optional[List[ObservableSnapshot]] = None,
        trajectory_enabled: bool = True,
        pacer_state: Optional[PhasePacerState] = None,
        pacer_enabled: bool = True,
    ) -> str:
        """把世界状态、反派时钟与节拍历史压缩为注入 prompt 的摘要文本。"""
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
        if clocks:
            adv_ctx = self.adversary_engine.format_prompt_context(
                clocks, recent_ticks=last_ticks, god_view=True
            )
            if adv_ctx:
                lines.append(adv_ctx)
        if beats:
            lines.append("已发生的节拍：")
            for i, b in enumerate(beats, 1):
                extra = f"（暗流：{b.adversary_move}）" if b.adversary_move.strip() else ""
                lines.append(f"- 第{i}拍：{b.event.description}{extra}")
        else:
            lines.append("（尚无节拍，从当前世界状态开始推演第一拍）")
        if trajectory_enabled and snapshots and len(snapshots) >= 2:
            strip = self.trajectory_observer.format_delay_strip(snapshots)
            if strip:
                lines.append(strip)
        if pacer_enabled and pacer_state is not None:
            p_ctx = self.phase_pacer.format_pacer_prompt(pacer_state, enabled=True)
            if p_ctx:
                lines.append(p_ctx)
        return "\n".join(lines)

    def _propose(
        self,
        line: _WorldLine,
        n: int,
        context_section: str,
        trajectory_enabled: bool = True,
        pacer_enabled: bool = True,
    ) -> List[SceneBeat]:
        """对一条世界线提议 n 个候选节拍（单次 LLM 调用）。"""
        state_summary = self._summarize_state(
            line.kg,
            line.beats,
            clocks=line.clocks,
            last_ticks=line.last_ticks,
            snapshots=line.snapshots,
            trajectory_enabled=trajectory_enabled,
            pacer_state=line.pacer_state,
            pacer_enabled=pacer_enabled,
        )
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

    @staticmethod
    def _signal_from_beat(beat: SceneBeat) -> TurnCouplingSignal:
        """从候选节拍轻量提取主角->反派耦合信号。"""
        blob = " ".join([beat.event.description, " ".join(beat.event.effects)])
        exposure = 0.25 if any(k in blob for k in ("战斗", "追", "暴露", "响", "攻", "冲突", "炸")) else 0.1
        setback = 0.35 if any(k in blob for k in ("伤", "败", "死", "被困", "陷阱", "失手", "失踪")) else 0.0
        interference = 0.35 if any(k in blob for k in ("摧毁", "破坏", "揭穿", "破解", "阻断", "反制", "封印")) else 0.0
        return TurnCouplingSignal(
            hero_exposure=exposure,
            hero_setback=setback,
            hero_interference=interference,
            time_cost=1.0,
        )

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
        adversary_clocks: Optional[List[AdversaryClock]] = None,
        adversary_enabled: bool = True,
        trajectory_enabled: bool = True,
        pacer_enabled: bool = True,
        pacer_manual_s: Optional[float] = None,
    ) -> SimulationResult:
        """运行束搜索推演，返回终选世界线的节拍轨迹（含耦合反派时钟演化）。

        Args:
            context: 原文上下文（用于构建初始 KG，超出 max_chars 取末尾窗口）。
            research_brief: 可选调研简报，作为推演参考知识。
            user_background: 用户补充的背景说明。
            reference: 同人模式参考作品上下文。
            style: 二重身写作风格上下文。
            depth: 推演步数（每步一个场景节拍）。
            branching: 每条世界线每步提议的候选数。
            beam: 束宽，每步全局保留的世界线数。
            adversary_clocks: 可选外部传入的反派/势力时钟；留空时自动从 Wiki/KG 锚定提取。
            adversary_enabled: 是否启用反派/势力耦合演化（默认开启；无敌对势力时静默）。
        """
        depth = max(1, depth)
        branching = max(1, branching)
        beam = max(1, beam)

        # 初始状态：以当前世界情况为系统初始条件
        ctx = context if len(context) <= self.max_chars else context[-self.max_chars:]
        base_kg = build_knowledge_graph(self.client, ctx, self.world_wiki)
        base_violations = self._violation_signatures(self.validator.validate(base_kg))

        # 初始化耦合反派/势力时钟（锚定注册，无敌对势力时保持空列表彻底静默）
        initial_clocks: List[AdversaryClock] = []
        if adversary_enabled:
            if adversary_clocks:
                initial_clocks = [c.clone() for c in adversary_clocks]
            else:
                initial_clocks = seed_adversary_clocks(
                    world_wiki=self.world_wiki,
                    kg=base_kg,
                    scenario=ctx,
                )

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

        initial_snaps: List[ObservableSnapshot] = []
        use_trajectory = bool(trajectory_enabled) and not is_pacing_override_text(user_background)
        if use_trajectory:
            initial_snaps = self.trajectory_observer.observe_text_segments(
                split_narrative_segments(ctx)
            )

        initial_pacer = PhasePacerState()
        use_pacer = (
            bool(pacer_enabled)
            and is_global_pacer_enabled()
            and not is_pacing_override_text(user_background)
        )
        if use_pacer:
            initial_pacer = self.phase_pacer.evaluate_from_prose(
                split_narrative_segments(ctx),
                active_clocks=initial_clocks,
                manual_s=pacer_manual_s,
            )

        lines = [
            _WorldLine(
                kg=base_kg,
                violations=base_violations,
                clocks=initial_clocks,
                snapshots=initial_snaps,
                pacer_state=initial_pacer,
            )
        ]
        explored = 1
        pruned = 0

        for _step in range(depth):
            next_lines: List[_WorldLine] = []
            for line in lines:
                candidates = self._propose(
                    line,
                    branching,
                    context_section,
                    trajectory_enabled=use_trajectory,
                    pacer_enabled=use_pacer,
                )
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
                # 束剪枝：按戏剧性评分降序（有反派反制/相变契合度时仅做严格有界微调，不颠覆高分/低分主序）
                survivors.sort(
                    key=lambda x: (
                        x[0].dramatic_score
                        + (0.3 if x[0].adversary_move.strip() else 0.0)
                        + (self.phase_pacer.candidate_beat_bonus(line.pacer_state, x[0]) if use_pacer else 0.0)
                    ),
                    reverse=True,
                )
                pruned += max(0, len(survivors) - beam)
                for beat, new_violations, trial_kg in survivors[:beam]:
                    branch_clocks = [c.clone() for c in line.clocks]
                    ticks: List[ClockTickEvent] = []
                    tension_bonus = 0.0
                    if adversary_enabled and branch_clocks:
                        ticks = self.adversary_engine.step_clocks(
                            branch_clocks, self._signal_from_beat(beat)
                        )
                        if beat.adversary_move.strip() or any(t.crossed_milestone for t in ticks):
                            tension_bonus = 0.3
                    next_snaps = list(line.snapshots)
                    if use_trajectory:
                        prev_snap = next_snaps[-1] if next_snaps else None
                        next_step = (prev_snap.step + 1) if prev_snap is not None else 1
                        next_snaps.append(
                            self.trajectory_observer.observe_beat(
                                prev_snap, beat, step=next_step, active_clocks=branch_clocks
                            )
                        )
                    next_pacer = line.pacer_state.clone()
                    pacer_bonus = 0.0
                    if use_pacer:
                        pacer_bonus = self.phase_pacer.candidate_beat_bonus(line.pacer_state, beat)
                        sig = self._signal_from_beat(beat)
                        threat_r = (
                            sum(
                                (c.progress / max(1, c.max_segments))
                                for c in branch_clocks
                                if c.status in ("active", "climax")
                            )
                            / max(1, sum(1 for c in branch_clocks if c.status in ("active", "climax")))
                            if branch_clocks
                            else 0.0
                        )
                        self.phase_pacer.step_pressure(
                            next_pacer,
                            active_threat_ratio=threat_r,
                            failure_cost=sig.hero_setback,
                            conflict_intensity=max(beat.dramatic_score / 10.0, sig.hero_exposure),
                            relief_recovery=(
                                0.55 if any(k in beat.event.description for k in ("休息", "休整", "撤离", "安全", "包扎")) else 0.0
                            ),
                            step_index=len(line.beats) + 1,
                        )
                    # 复用试算 KG（已含本拍事件与状态补丁），免二次克隆
                    vio_sigs = line.violations | self._violation_signatures(new_violations)
                    next_lines.append(_WorldLine(
                        kg=trial_kg,
                        beats=line.beats + [beat],
                        score=line.score + beat.dramatic_score + tension_bonus + pacer_bonus,
                        violations=vio_sigs,
                        clocks=branch_clocks,
                        last_ticks=ticks,
                        snapshots=next_snaps,
                        pacer_state=next_pacer,
                    ))
                    explored += 1
            if not next_lines:
                break
            # 全局束剪枝：只保留评分最高的 beam 条世界线
            next_lines.sort(key=lambda l: l.score, reverse=True)
            pruned += max(0, len(next_lines) - beam)
            lines = next_lines[:beam]

        best = max(lines, key=lambda l: l.score) if lines else None
        obs_strip = (
            self.trajectory_observer.format_delay_strip(best.snapshots)
            if (best and use_trajectory)
            else ""
        )
        return SimulationResult(
            beats=best.beats if best else [],
            depth=len(best.beats) if best else 0,
            lines_explored=explored,
            lines_pruned=pruned,
            adversary_clocks=[c.model_dump() for c in best.clocks] if best else [],
            observable_trajectory=obs_strip,
            phase_pacer=(best.pacer_state.to_public_dict(enabled=use_pacer) if best else None),
        )
