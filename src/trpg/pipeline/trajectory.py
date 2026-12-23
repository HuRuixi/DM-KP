"""TRPG 可插拔低维可观测量延迟状态轨迹控制器（第 10 个核心架构环节）。

将共享 Takens 延迟状态轨迹内核接入 TRPG 会话与上下文管理器：
- 仅从已落地的公开状态（资源耗损比、负面状态、最近检定成败、活跃暗流数值进度、
  当前公开场景与最近公开消息词法）确定性计算四元组，零 LLM 额外输出负担，绝不泄露私密信息。
- OOC / 修正指令轮彻底静默不注入旧轨迹惯性，并在回合收尾时按修正语义原地回调或重置轨迹。
- 玩家显式要求放缓/休整/重置节奏时自动让路，绝不强行延续旧趋势。
"""

import re
from abc import ABC, abstractmethod
from typing import Optional

from writing_assistant import (
    DEFAULT_DELAY_WINDOW,
    MAX_OBSERVABLE_TRACE,
    DeterministicTakensObserver,
    ObservableSnapshot,
    TrajectoryObserver,
    is_pacing_override_text,
    score_text_signals,
)

from ..models import SessionPatch, SessionState
from .interfaces import ParsedPlayerInput

_RESET_TRACE_RE = re.compile(r"(?:重置|清空|清除|抹除).{0,6}(?:轨迹|惯性|时序)")
_RELAX_CORRECTION_RE = re.compile(
    r"(?:放缓|放松|轻松|平静|缓和|舒缓|没那么紧张|太紧|太压抑|很安全|已经安全|并无危险|没有危险|休息|休整)"
)


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(value)))


def _mood_label(tension_s: float, relief_hits: int, high_hits: int) -> str:
    if relief_hits > high_hits and tension_s < 0.36:
        return "舒缓"
    if tension_s < 0.30:
        return "平静"
    if tension_s < 0.52:
        return "悬疑"
    if tension_s < 0.75:
        return "紧绷"
    return "激昂"


class TrajectoryController(ABC):
    """TRPG 低维可观测量延迟状态轨迹控制器抽象接口。"""

    upgrade_hint: str = (
        "当前为基于公开资源、检定成败、暗流数值占比与场景词法的确定性 Takens 延迟观测器；"
        "可升级为多角色情绪张力场与语义嵌入位移观测器。"
    )

    @abstractmethod
    def record_turn(
        self,
        state: SessionState,
        patch: Optional[SessionPatch] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Optional[ObservableSnapshot]:
        """在回合收尾时记录或按玩家修正原地调整低维状态快照。"""

    @abstractmethod
    def format_dm_context(
        self,
        state: SessionState,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> str:
        """导出可注入 DM 上下文的低维延迟时序条；静默条件满足时返回空串。"""


class DefaultTrajectoryController(TrajectoryController):
    """基于公开状态与词法信号的确定性 TRPG Takens 轨迹控制器。"""

    upgrade_hint: str = (
        "当前为基于公开资源耗损、检定成败、暗流数值进度与场景词法的确定性观测实现；"
        "可升级为多角色情绪张力场与语义嵌入步长（ΔP）观测器。"
    )

    def __init__(
        self,
        observer: Optional[TrajectoryObserver] = None,
        window: int = DEFAULT_DELAY_WINDOW,
        max_trace: int = MAX_OBSERVABLE_TRACE,
    ):
        self.observer: TrajectoryObserver = observer or DeterministicTakensObserver()
        self.window = max(2, int(window))
        self.max_trace = max(4, int(max_trace))

    def _resource_stress(self, state: SessionState) -> float:
        """读取主角公开资源（HP/SAN/HUM 等）的最大耗损比例与负面状态压力。"""
        sheet = state.persona.sheet if state.mode == "扮演" else None
        if sheet is None:
            return 0.0
        max_depletion = 0.0
        for key in ("HP", "SAN", "HUM", "MP"):
            res = sheet.resources.get(key)
            if res is not None and res.max > 0:
                depletion = _clamp(1.0 - (res.current / res.max))
                if depletion > max_depletion:
                    max_depletion = depletion
        cond_boost = min(0.28, len(sheet.conditions or []) * 0.10)
        return _clamp(max_depletion * 0.55 + cond_boost, 0.0, 0.70)

    def _recent_check_delta(self, state: SessionState) -> float:
        """从最近 3 条公开 system 检定消息中提取轻量张力偏移。"""
        sys_msgs = [m.content for m in state.messages[-6:] if m.kind == "system"][-3:]
        delta = 0.0
        for text in sys_msgs:
            if "大失败" in text:
                delta += 0.22
            elif "失败" in text:
                delta += 0.10
            elif "大成功" in text:
                delta -= 0.08
            elif "成功" in text:
                delta -= 0.04
        return _clamp(delta, -0.14, 0.30)

    def _adversary_ratio(self, state: SessionState) -> float:
        """仅读取活跃态势时钟的数值比例（严禁读取未揭露 name 或 secret_agenda）。"""
        if not state.adversary_enabled or not state.adversary_clocks:
            return 0.0
        ratios = []
        for clk in state.adversary_clocks:
            if clk.status not in ("active", "climax"):
                continue
            prog_ratio = _clamp(clk.progress / max(1, clk.max_segments))
            alert_ratio = _clamp(float(clk.alertness))
            ratios.append(0.6 * prog_ratio + 0.4 * alert_ratio)
        if not ratios:
            return 0.0
        return sum(ratios) / len(ratios)

    def record_turn(
        self,
        state: SessionState,
        patch: Optional[SessionPatch] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Optional[ObservableSnapshot]:
        if not state.trajectory_enabled:
            return None

        # OOC / 修正指令：绝不追加陈旧惯性点；支持重置或原地回调当前快照
        if parsed_input is not None and parsed_input.intent in ("correction", "ooc"):
            clean = (parsed_input.clean_text or parsed_input.raw_text or "").strip()
            if _RESET_TRACE_RE.search(clean):
                state.observable_trace = []
                return None
            if state.observable_trace:
                last = state.observable_trace[-1]
                if patch is not None and patch.scene is not None:
                    if patch.scene.location and patch.scene.location.strip():
                        last.location = patch.scene.location.strip()[:12]
                    if patch.scene.mood and patch.scene.mood.strip():
                        last.mood = patch.scene.mood.strip()[:10]
                if _RELAX_CORRECTION_RE.search(clean):
                    last.tension_s = round(max(0.12, min(last.tension_s, 0.25)), 2)
                    if not (patch and patch.scene and patch.scene.mood and patch.scene.mood.strip()):
                        last.mood = "舒缓"
                    last.note = "玩家修正"
                return last
            return None

        # 正常叙事回合：确定性融合公开状态与近期文本信号
        last_dm = next((m.content for m in reversed(state.messages[-6:]) if m.kind == "dm"), "")
        last_user = next((m.content for m in reversed(state.messages[-6:]) if m.kind == "user"), "")
        combined_text = f"{last_user}\n{last_dm}".strip()
        sig = score_text_signals(combined_text)
        user_sig = score_text_signals(last_user) if last_user else None

        res_stress = self._resource_stress(state)
        check_delta = self._recent_check_delta(state)
        adv_ratio = self._adversary_ratio(state)

        raw_s = (
            sig["raw_tension"]
            + 0.32 * res_stress
            + check_delta
            + 0.14 * adv_ratio
        )
        if sig["relief_hits"] > sig["high_hits"] and check_delta <= 0:
            raw_s -= 0.14
        raw_s = _clamp(raw_s, 0.06, 0.98)

        # 主动介入度：导演 continue 无玩家输入时视为低介入旁观
        if parsed_input is None and not last_user:
            raw_x = 0.30
        elif user_sig is not None:
            raw_x = user_sig["raw_involvement"]
        else:
            raw_x = 0.50

        prev = state.observable_trace[-1] if state.observable_trace else None
        if prev is None:
            s_val = raw_s
            x_val = raw_x
        else:
            alpha_s = 0.72 if (sig["relief_hits"] > sig["high_hits"]) else 0.58
            s_val = (1.0 - alpha_s) * prev.tension_s + alpha_s * raw_s
            x_val = 0.42 * prev.involvement_x + 0.58 * raw_x

        s_val = round(_clamp(s_val, 0.05, 0.98), 2)
        x_val = round(_clamp(x_val, 0.15, 0.95), 2)

        scene_loc = (state.scene.location or "").strip()
        location = (scene_loc or sig["location"] or (prev.location if prev else ""))[:12]

        scene_mood = (state.scene.mood or "").strip()
        if scene_mood and (prev is None or scene_mood != prev.mood or sig["relief_hits"] == 0):
            mood = scene_mood[:10]
        else:
            mood = _mood_label(s_val, sig["relief_hits"], sig["high_hits"])

        note = "休整" if (sig["relief_hits"] > sig["high_hits"] and s_val < 0.35) else ""
        # 在 _end_round_events 中，memory_maintainer.maintain_round 尚未将 state.round + 1
        cur_step = max(1, int(state.round) + 1)

        snap = ObservableSnapshot(
            step=cur_step,
            tension_s=s_val,
            involvement_x=x_val,
            location=location,
            mood=mood,
            note=note,
        )
        if state.observable_trace and state.observable_trace[-1].step == cur_step:
            state.observable_trace[-1] = snap
        else:
            state.observable_trace.append(snap)
        if len(state.observable_trace) > self.max_trace:
            state.observable_trace = state.observable_trace[-self.max_trace :]
        return snap

    def format_dm_context(
        self,
        state: SessionState,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> str:
        if not state.trajectory_enabled:
            return ""
        if len(state.observable_trace) < 2:
            return ""
        # OOC / 修正指令轮彻底静默，防止旧惯性对抗玩家修正
        if parsed_input is not None and parsed_input.intent in ("correction", "ooc"):
            return ""
        # 玩家当轮行动显式要求放缓/休整/重置时自动退让
        if parsed_input is not None and is_pacing_override_text(parsed_input.clean_text):
            return ""
        return self.observer.format_delay_strip(
            state.observable_trace,
            window=self.window,
            header="【近期叙事状态轨迹（Takens 延迟观测，仅供参考）】",
        )
