"""叙事压力 / 苦难参数 s 驱动的相变节拍器（Phase-Transition Pacer）共享内核。

【测试特性 / Experimental Beta】
理论依据：Monteiro & Mustaro (2012)《Hero's journey in bifurcation diagram》的控制参数分岔模型：
- 第一幕 · 稳态探索区（s < 0.34）：铺垫世界、人物与表层线索，避免过早亮出终极底牌；
  连续多步低位平缓停滞时温和提示可浮现局部契机。
- 第二幕 · 分岔混沌区（0.34 <= s < 0.58）：鼓励两难抉择、立场分歧与行动代价。
- 第三幕 · 收敛决意区（s >= 0.58）：引导收束支线、回收已埋伏笔并面向核心矛盾决断。

防痛点硬约束：
1. 三层随时可关：支持系统全局总开关（环境变量 DMKP_PHASE_PACER / 运行态覆盖）、单局会话开关、单部作品开关。
2. 零 LLM 输出负担：s、regime 与 stagnant_steps 100% 由 Python 从公开状态与实际文本确定性计算。
3. 软性参考而非剧本锁：单步变化有界、休整可自由回落、绝不篡改门禁 phase、绝不含检定触发词。
"""

import os
import threading
from abc import ABC, abstractmethod
from typing import Any, Dict, Literal, Optional, Sequence, Union

from pydantic import BaseModel, Field

from .trajectory import (
    is_pacing_override_text,
    score_text_signals,
    split_narrative_segments,
)

# -------------------- 常量与全局测试特性开关 --------------------

BIFURCATION_S1 = 0.34
BIFURCATION_S2 = 0.58
DEFAULT_INITIAL_PRESSURE_S = 0.18
STAGNATION_STEP_THRESHOLD = 4

PACER_GUARDRAIL_NOTE = (
    "（注：以上相变阶段仅为测试性节奏参考，绝非硬性剧本指令；"
    "必须无条件优先服从玩家/作者当轮的行动意图、休整撤离或场外修正，"
    "严禁按头推进或虚构未登记的角色、势力与技能。）"
)

_global_pacer_lock = threading.Lock()
_global_pacer_override: Optional[bool] = None

NarrativeRegime = Literal["exploration", "bifurcation", "convergence"]


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(value)))


def is_global_pacer_enabled() -> bool:
    """查询系统级相变节拍器总开关（内存覆盖优先，其次读取环境变量 DMKP_PHASE_PACER）。"""
    with _global_pacer_lock:
        if _global_pacer_override is not None:
            return bool(_global_pacer_override)
    raw = os.getenv("DMKP_PHASE_PACER", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def set_global_pacer_enabled(enabled: Optional[bool]) -> bool:
    """设置系统级相变节拍器内存总开关（传 None 恢复读取环境变量）。"""
    global _global_pacer_override
    with _global_pacer_lock:
        _global_pacer_override = None if enabled is None else bool(enabled)
    return is_global_pacer_enabled()


def regime_for_s(s: float) -> NarrativeRegime:
    """按 Monteiro 双分岔临界点将归一化压力 s 映射为三幕相区。"""
    val = _clamp(s)
    if val < BIFURCATION_S1:
        return "exploration"
    if val < BIFURCATION_S2:
        return "bifurcation"
    return "convergence"


def regime_label(regime: str) -> str:
    """返回相区对应的中文展示标签。"""
    mapping = {
        "exploration": "第一幕·稳态探索区",
        "bifurcation": "第二幕·分岔混沌区",
        "convergence": "第三幕·收敛决意区",
    }
    return mapping.get(regime, "第一幕·稳态探索区")


# -------------------- 状态数据模型 --------------------


class PhasePacerState(BaseModel):
    """相变节拍器的公开可持久化状态（仅含归一化标量与相区标签，绝不含剧透）。"""

    pressure_s: float = Field(
        default=DEFAULT_INITIAL_PRESSURE_S,
        ge=0.0,
        le=1.0,
        description="自动累积的归一化叙事压力/苦难参数 s ∈ [0,1]",
    )
    regime: NarrativeRegime = Field(
        default="exploration", description="当前所处的分岔相区"
    )
    stagnant_steps: int = Field(
        default=0, ge=0, description="在稳态探索区连续低幅度停滞的步数"
    )
    manual_override: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="用户手动指定的压力覆盖值（为空时使用自动值）",
    )
    last_delta: float = Field(default=0.0, description="最近一步自动压力变化量")
    updated_step: int = Field(default=0, ge=0, description="最近更新步序号")

    @property
    def effective_s(self) -> float:
        base = self.manual_override if self.manual_override is not None else self.pressure_s
        return round(_clamp(base), 2)

    def sync_regime(self) -> "PhasePacerState":
        """根据当前生效压力值同步更新相区标签。"""
        self.regime = regime_for_s(self.effective_s)
        return self

    def clone(self) -> "PhasePacerState":
        """返回深拷贝快照。"""
        return self.model_copy(deep=True)

    def to_public_dict(self, enabled: bool = True) -> Dict[str, Any]:
        """导出可安全下发前端的公开状态字典。"""
        eff = self.effective_s
        reg = regime_for_s(eff)
        return {
            "enabled": bool(enabled),
            "experimental": True,
            "pressure_s": eff,
            "auto_pressure_s": round(self.pressure_s, 2),
            "regime": reg,
            "regime_label": regime_label(reg),
            "thresholds": [BIFURCATION_S1, BIFURCATION_S2],
            "stagnant_steps": int(self.stagnant_steps),
            "stagnation_nudge": bool(
                enabled and reg == "exploration" and self.stagnant_steps >= STAGNATION_STEP_THRESHOLD
            ),
            "manual_override": (
                round(self.manual_override, 2) if self.manual_override is not None else None
            ),
            "last_delta": round(self.last_delta, 3),
            "updated_step": int(self.updated_step),
        }


# -------------------- 可插拔抽象基类与默认实现 --------------------


class PhaseTransitionPacer(ABC):
    """叙事压力 s 相变节拍器抽象接口。"""

    upgrade_hint: str = (
        "当前为 Monteiro 双分岔阈值（s1=0.34, s2=0.58）确定性累积压力节拍器；"
        "可升级为自适应战役长度曲线与多线张力耦合节拍器。"
    )

    @abstractmethod
    def step_pressure(
        self,
        pacer_state: PhasePacerState,
        *,
        resource_attrition: float = 0.0,
        active_threat_ratio: float = 0.0,
        failure_cost: float = 0.0,
        conflict_intensity: float = 0.0,
        relief_recovery: float = 0.0,
        step_index: int = 0,
    ) -> PhasePacerState:
        """按有界动力学方程推进单步压力标量并更新相区与停滞计数。"""

    @abstractmethod
    def evaluate_from_prose(
        self,
        segments: Sequence[str],
        *,
        active_clocks: Optional[Sequence[Any]] = None,
        manual_s: Optional[float] = None,
    ) -> PhasePacerState:
        """从近期正文段落列表实时确定性评估相变节拍状态（无陈旧缓存）。"""

    @abstractmethod
    def candidate_beat_bonus(self, pacer_state: PhasePacerState, beat: Any) -> float:
        """为束搜索世界推演候选节拍提供严格有界的微幅契合度偏置。"""

    @abstractmethod
    def format_pacer_prompt(
        self,
        pacer_state: PhasePacerState,
        *,
        enabled: bool = True,
        override_hint: str = "",
        allow_stagnation_nudge: bool = True,
        header: str = "【相变节拍参考（测试特性 · 软性建议）】",
    ) -> str:
        """生成面向 DM / PlotAgent 的软性阶段提示；关闭或遇转向指令时返回空串。"""


class MonteiroBifurcationPacer(PhaseTransitionPacer):
    """基于 Monteiro & Mustaro (2012) 双分岔临界点的确定性相变节拍器。"""

    upgrade_hint: str = (
        "当前为 Monteiro 双分岔阈值（s1=0.34, s2=0.58）确定性累积压力节拍器；"
        "可升级为自适应战役长度曲线与多线张力耦合节拍器。"
    )

    def step_pressure(
        self,
        pacer_state: PhasePacerState,
        *,
        resource_attrition: float = 0.0,
        active_threat_ratio: float = 0.0,
        failure_cost: float = 0.0,
        conflict_intensity: float = 0.0,
        relief_recovery: float = 0.0,
        step_index: int = 0,
    ) -> PhasePacerState:
        old_s = float(pacer_state.pressure_s)
        r_attr = _clamp(resource_attrition)
        t_ratio = _clamp(active_threat_ratio)
        f_cost = _clamp(failure_cost)
        c_int = _clamp(conflict_intensity)
        relief = _clamp(relief_recovery)

        # 单步变化严格有界（上升 <= +0.15，回落 >= -0.18），杜绝首回合直接跳至终局
        upward = 0.02 + 0.11 * c_int + 0.13 * f_cost + 0.10 * r_attr + 0.08 * t_ratio
        downward = 0.16 * relief
        delta = _clamp(upward - downward, -0.18, 0.15)
        new_s = old_s + delta

        # 非明显休整时，资源耗损与活跃威胁提供温和结构性底线牵引
        if relief < 0.40:
            structural_floor = 0.32 * r_attr + 0.22 * t_ratio
            if new_s < structural_floor:
                new_s = 0.65 * new_s + 0.35 * structural_floor
            new_s = _clamp(new_s, 0.08, 0.98)
        else:
            new_s = _clamp(new_s, 0.10, 0.98)

        new_s = round(new_s, 2)
        pacer_state.pressure_s = new_s
        pacer_state.last_delta = round(new_s - old_s, 3)
        pacer_state.updated_step = max(0, int(step_index))
        pacer_state.sync_regime()

        if pacer_state.regime == "exploration" and abs(pacer_state.last_delta) < 0.035 and relief < 0.35:
            pacer_state.stagnant_steps = int(pacer_state.stagnant_steps) + 1
        else:
            pacer_state.stagnant_steps = 0
        return pacer_state

    def evaluate_from_prose(
        self,
        segments: Sequence[str],
        *,
        active_clocks: Optional[Sequence[Any]] = None,
        manual_s: Optional[float] = None,
    ) -> PhasePacerState:
        state = PhasePacerState()
        threat_ratio = 0.0
        if active_clocks:
            ratios = []
            for clk in active_clocks:
                status = getattr(clk, "status", "active")
                if status not in ("active", "climax"):
                    continue
                max_seg = max(1, int(getattr(clk, "max_segments", 6) or 6))
                prog = float(getattr(clk, "progress", 0) or 0)
                ratios.append(_clamp(prog / max_seg))
            if ratios:
                threat_ratio = sum(ratios) / len(ratios)

        cleaned = [s.strip() for s in (segments or []) if s and s.strip()]
        for idx, seg in enumerate(cleaned, 1):
            sig = score_text_signals(seg)
            conflict = _clamp((sig["raw_tension"] - 0.24) / 0.65)
            relief = _clamp(sig["relief_hits"] * 0.30 - sig["high_hits"] * 0.15)
            self.step_pressure(
                state,
                active_threat_ratio=threat_ratio,
                conflict_intensity=conflict,
                relief_recovery=relief,
                step_index=idx,
            )

        if manual_s is not None:
            state.manual_override = round(_clamp(manual_s), 2)
        state.sync_regime()
        return state

    def candidate_beat_bonus(self, pacer_state: PhasePacerState, beat: Any) -> float:
        """返回严格有界（[-0.25, +0.38]）的平局决胜偏置，绝不颠覆高分/低分主序。"""
        reg = regime_for_s(pacer_state.effective_s)
        score = float(getattr(beat, "dramatic_score", 5.0) or 5.0)
        changes = getattr(beat, "state_changes", None) or []
        adv_move = str(getattr(beat, "adversary_move", "") or "").strip()
        event = getattr(beat, "event", None)
        participants = getattr(event, "participants", None) or []

        if reg == "exploration":
            if pacer_state.stagnant_steps >= STAGNATION_STEP_THRESHOLD and (score >= 7 or changes):
                return 0.35
            if 4 <= score <= 7:
                return 0.20
            if score >= 9:
                return -0.20
            return 0.0
        if reg == "bifurcation":
            if changes or adv_move or len(participants) >= 2:
                return 0.32
            return 0.0
        # convergence
        return 0.35 if score >= 7 else 0.0

    def format_pacer_prompt(
        self,
        pacer_state: PhasePacerState,
        *,
        enabled: bool = True,
        override_hint: str = "",
        allow_stagnation_nudge: bool = True,
        header: str = "【相变节拍参考（测试特性 · 软性建议）】",
    ) -> str:
        if not enabled or not is_global_pacer_enabled():
            return ""
        if override_hint and is_pacing_override_text(override_hint):
            return ""

        eff_s = pacer_state.effective_s
        reg = regime_for_s(eff_s)
        label = regime_label(reg)
        override_tag = "（手动指定）" if pacer_state.manual_override is not None else ""

        if reg == "exploration":
            if allow_stagnation_nudge and pacer_state.stagnant_steps >= STAGNATION_STEP_THRESHOLD:
                guidance = (
                    f"当前处于{label}且已连续 {pacer_state.stagnant_steps} 步低位平缓。"
                    "若符合当下场景逻辑，可温和浮现一枚与现有角色/地点/Wiki 相关的新线索或局部契机，"
                    "引发推进感；严禁凭空造出未登记的敌人或强行截断休整。"
                )
            else:
                guidance = (
                    f"当前处于{label}。优先铺垫环境细节、人物互动与表层线索，"
                    "暂缓过早亮出终极底牌或全盘真相。"
                )
        elif reg == "bifurcation":
            guidance = (
                f"当前处于{label}。适合呈现两难抉择、盟友立场分歧、情报侧面反转或“行动伴随代价”，"
                "保留多路径不确定性，避免单线平推。"
            )
        else:
            guidance = (
                f"当前处于{label}。建议减少发散无关新支线，优先呼应并回收已登场的线索、伏笔与核心矛盾，"
                "向关键决断收束；若主角主动撤离或化解，压力仍可自然回落。"
            )

        return (
            f"{header}\n"
            f"当前压力参数 s={eff_s:.2f}{override_tag}（分岔阈值 s1={BIFURCATION_S1:.2f} / s2={BIFURCATION_S2:.2f}）｜{guidance}\n"
            f"{PACER_GUARDRAIL_NOTE}"
        )


def build_prose_pacer_context(
    text_or_segments: Union[str, Sequence[str]],
    *,
    enabled: bool = True,
    active_clocks: Optional[Sequence[Any]] = None,
    manual_s: Optional[float] = None,
    override_hint: str = "",
    pacer: Optional[PhaseTransitionPacer] = None,
) -> str:
    """便捷函数：实时评估正文/共创片段并返回可注入 prompt 的相变节拍软性提示。"""
    if not enabled or not is_global_pacer_enabled():
        return ""
    if override_hint and is_pacing_override_text(override_hint):
        return ""
    if isinstance(text_or_segments, str):
        segments = split_narrative_segments(text_or_segments, max_segments=8)
    else:
        segments = [s.strip() for s in text_or_segments if s and s.strip()]
    if not segments and manual_s is None:
        return ""
    impl = pacer or MonteiroBifurcationPacer()
    st = impl.evaluate_from_prose(segments, active_clocks=active_clocks, manual_s=manual_s)
    return impl.format_pacer_prompt(st, enabled=enabled, override_hint=override_hint)
