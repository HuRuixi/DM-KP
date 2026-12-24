"""TRPG 可插拔相变节拍器控制器（第 11 个核心架构环节 · 测试特性 Beta）。

将共享 Monteiro 双分岔相变节拍器接入 TRPG 会话与上下文管理器：
- 仅读取公开状态（资源耗损、活跃暗流数值进度、公开检定失败信号、近期公开消息词法），
  零 LLM 额外输出负担，严禁读取未揭露反派真名/阴谋或私密设定。
- 支持全局总开关（DMKP_PHASE_PACER / /api/settings/features）与单局开关双层控制。
- OOC / 修正指令轮彻底静默，并识别“关闭节拍器 / 重置节拍器 / 高潮太早”自然语言纠偏。
- 绝不篡改 LangGraph 门禁的 SessionState.phase。
"""

import re
from abc import ABC, abstractmethod
from typing import Optional

from writing_assistant import (
    MonteiroBifurcationPacer,
    PhasePacerState,
    PhaseTransitionPacer,
    is_global_pacer_enabled,
    is_pacing_override_text,
    score_text_signals,
)

from ..models import SessionPatch, SessionState
from .interfaces import ParsedPlayerInput

_DISABLE_PACER_RE = re.compile(r"(?:关闭|停用|禁用).{0,6}节拍器")
_RESET_PACER_RE = re.compile(r"(?:重置|清空|归零).{0,6}(?:节拍器|叙事压力|相变)")
_REDUCE_PRESSURE_RE = re.compile(
    r"(?:太早|太快|太急|太紧|太压抑|先别|缓一缓|放缓|放松|轻松|平静|缓和|安全|无危险|休息|休整|退回)"
)


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(value)))


class PhasePacerController(ABC):
    """TRPG 叙事压力 s 相变节拍器控制器抽象接口。"""

    upgrade_hint: str = (
        "当前为 Monteiro 双分岔阈值（s1=0.34, s2=0.58）确定性相变节拍器（测试特性）；"
        "可升级为自适应战役长度曲线与多线张力耦合节拍器。"
    )

    @abstractmethod
    def step_turn(
        self,
        state: SessionState,
        patch: Optional[SessionPatch] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Optional[PhasePacerState]:
        """在回合收尾时推进或按玩家修正回调/关闭相变节拍器状态。"""

    @abstractmethod
    def format_dm_context(
        self,
        state: SessionState,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> str:
        """导出可注入 DM 上下文的软性阶段提示；关闭或静默条件满足时返回空串。"""


class DefaultPhasePacerController(PhasePacerController):
    """基于公开状态与双分岔阈值的确定性 TRPG 相变节拍器控制器。"""

    upgrade_hint: str = (
        "当前为 Monteiro 双分岔阈值（s1=0.34, s2=0.58）确定性相变节拍器（测试特性）；"
        "可升级为自适应战役长度曲线与多线张力耦合节拍器。"
    )

    def __init__(self, pacer: Optional[PhaseTransitionPacer] = None):
        self.pacer: PhaseTransitionPacer = pacer or MonteiroBifurcationPacer()

    def is_active(self, state: SessionState) -> bool:
        """同时满足单局开关与全局测试特性总开关时才生效。"""
        return bool(state.pacer_enabled and is_global_pacer_enabled())

    def _resource_attrition(self, state: SessionState) -> float:
        sheet = state.persona.sheet if state.mode == "扮演" else None
        if sheet is None:
            return 0.0
        max_loss = 0.0
        for key in ("HP", "SAN", "HUM", "MP"):
            res = sheet.resources.get(key)
            if res is not None and res.max > 0:
                loss = _clamp(1.0 - (res.current / res.max))
                if loss > max_loss:
                    max_loss = loss
        cond_boost = min(0.30, len(sheet.conditions or []) * 0.12)
        return _clamp(max_loss * 0.65 + cond_boost)

    def _active_threat_ratio(self, state: SessionState) -> float:
        """仅读取活跃态势时钟的数值进度与警戒比例（绝不读取未揭露 name 或 secret_agenda）。"""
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

    def _recent_failure_cost(self, state: SessionState) -> float:
        sys_msgs = [m.content for m in state.messages[-6:] if m.kind == "system"][-3:]
        cost = 0.0
        for text in sys_msgs:
            if "大失败" in text:
                cost += 0.85
            elif "失败" in text:
                cost += 0.45
        return _clamp(cost)

    def step_turn(
        self,
        state: SessionState,
        patch: Optional[SessionPatch] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Optional[PhasePacerState]:
        if not self.is_active(state):
            return None

        # OOC / 修正指令优先：支持关闭、重置与大幅降压；其余纠偏冻结不推进
        if parsed_input is not None and parsed_input.intent in ("correction", "ooc"):
            clean = (parsed_input.clean_text or parsed_input.raw_text or "").strip()
            if _DISABLE_PACER_RE.search(clean):
                state.pacer_enabled = False
                return state.pacer_state
            if _RESET_PACER_RE.search(clean):
                state.pacer_state = PhasePacerState()
                return state.pacer_state
            if _REDUCE_PRESSURE_RE.search(clean):
                new_s = round(max(0.10, state.pacer_state.effective_s - 0.20), 2)
                state.pacer_state.pressure_s = new_s
                state.pacer_state.manual_override = None
                state.pacer_state.stagnant_steps = 0
                state.pacer_state.last_delta = -0.20
                state.pacer_state.sync_regime()
                return state.pacer_state
            return state.pacer_state

        # 正常叙事回合：从公开状态与近期公开消息确定性推进压力参数
        last_dm = next((m.content for m in reversed(state.messages[-6:]) if m.kind == "dm"), "")
        last_user = next((m.content for m in reversed(state.messages[-6:]) if m.kind == "user"), "")
        sig = score_text_signals(f"{last_user}\n{last_dm}".strip())

        conflict = _clamp((sig["raw_tension"] - 0.24) / 0.65)
        relief = _clamp(sig["relief_hits"] * 0.30 - sig["high_hits"] * 0.15)
        return self.pacer.step_pressure(
            state.pacer_state,
            resource_attrition=self._resource_attrition(state),
            active_threat_ratio=self._active_threat_ratio(state),
            failure_cost=self._recent_failure_cost(state),
            conflict_intensity=conflict,
            relief_recovery=relief,
            step_index=max(1, int(state.round) + 1),
        )

    def format_dm_context(
        self,
        state: SessionState,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> str:
        if not self.is_active(state):
            return ""
        # 开团第 0 回合（且无手动指定 s）保持静默，不打扰开场叙事
        if state.round == 0 and state.pacer_state.manual_override is None:
            return ""
        if parsed_input is not None and parsed_input.intent in ("correction", "ooc"):
            return ""
        override_hint = parsed_input.clean_text if parsed_input is not None else ""
        if override_hint and is_pacing_override_text(override_hint):
            return ""
        # 若玩家当轮明显在休整/放松，不弹出低位停滞推进提示
        allow_nudge = True
        if override_hint:
            sig = score_text_signals(override_hint)
            if sig["relief_hits"] > sig["high_hits"]:
                allow_nudge = False
        prompt = self.pacer.format_pacer_prompt(
            state.pacer_state,
            enabled=True,
            override_hint=override_hint,
            allow_stagnation_nudge=allow_nudge,
        )
        if prompt and getattr(state, "prep_mode", "structured") == "open_world":
            prompt = (
                prompt.replace("第一幕·稳态探索区", "稳态探索期")
                .replace("第二幕·分岔混沌区", "分岔发酵期")
                .replace("第三幕·收敛决意区", "局势升温发酵区")
                .replace(
                    "建议减少发散无关新支线，优先呼应并回收已登场的线索、伏笔与核心矛盾，向关键决断收束",
                    "局势升温，围绕当前最活跃的矛盾自然发酵，不强制收尾三幕",
                )
            )
            prompt += "\n（开放世界沙盒模式：无强制三幕结局，按局势自由演进。）"
        return prompt
