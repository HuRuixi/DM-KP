"""TRPG 端耦合反派 / 势力时钟适配器（复用 writing_assistant.adversary 内核）。"""

from abc import ABC, abstractmethod
from typing import List, Optional

from writing_assistant.adversary import (
    AdversaryDynamicsEngine,
    ClockTickEvent,
    CoupledMapAdversaryEngine,
    TurnCouplingSignal,
)

from ..models import SessionPatch, SessionState
from .interfaces import ParsedPlayerInput

_EXPOSURE_WORDS = ("攻击", "开枪", "射击", "爆炸", "战斗", "大喊", "破门", "砸", "硬闯", "追", "暴露", "挥砍", "吵")
_STEALTH_WORDS = ("潜行", "隐匿", "悄悄", "轻声", "躲", "潜伏", "屏息", "绕开", "观察")
_INTERFERENCE_WORDS = ("破坏", "摧毁", "阻断", "揭穿", "拆穿", "破解", "销毁", "封印", "反制", "救出", "化解")


class AdversaryController(ABC):
    """TRPG 回合级反派耦合控制接口（可升级为独立 LLM VillainAgent）。"""

    upgrade_hint: str = "当前为耦合非线性势能映射控制器；可升级为独立多智能体 VillainAgent 幕后博弈。"

    @abstractmethod
    def compute_turn_signal(
        self,
        state: SessionState,
        patch: Optional[SessionPatch] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> TurnCouplingSignal:
        """根据本轮行动、检定成败与角色伤势计算耦合信号。"""

    @abstractmethod
    def step_turn(
        self,
        state: SessionState,
        patch: Optional[SessionPatch] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> List[ClockTickEvent]:
        """推进当前会话的幕后时钟，返回跨过离散刻度的 ClockTickEvent 列表。"""

    @abstractmethod
    def format_gm_context(
        self,
        state: SessionState,
        recent_ticks: Optional[List[ClockTickEvent]] = None,
    ) -> str:
        """生成仅注入主持人模型的幕后反派时钟上下文（无活跃时钟返回空串）。"""


class DefaultAdversaryController(AdversaryController):
    """默认实现：包装 CoupledMapAdversaryEngine，遵循静默冷却、非门禁与 OOC 冻结原则。"""

    upgrade_hint = "当前为非线性势能累积+冷却映射；可升级为独立多智能体 VillainAgent 博弈推演。"

    def __init__(self, engine: Optional[AdversaryDynamicsEngine] = None):
        self.engine: AdversaryDynamicsEngine = engine or CoupledMapAdversaryEngine()

    def compute_turn_signal(
        self,
        state: SessionState,
        patch: Optional[SessionPatch] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> TurnCouplingSignal:
        exposure = 0.1
        setback = 0.0
        interference = 0.0
        time_cost = 1.0

        # 扫描最近一条玩家发言
        user_text = parsed_input.clean_text if (parsed_input and parsed_input.clean_text) else ""
        if not user_text:
            for msg in reversed(state.messages[-6:]):
                if msg.kind == "user":
                    user_text = msg.content
                    break

        if user_text:
            if any(k in user_text for k in _EXPOSURE_WORDS):
                exposure = 0.45
            elif any(k in user_text for k in _STEALTH_WORDS):
                exposure = 0.0
            if any(k in user_text for k in _INTERFERENCE_WORDS):
                interference = 0.35

        # 扫描本轮最近一次检定结果
        for msg in reversed(state.messages[-6:]):
            if msg.kind == "system" and isinstance(msg.meta.get("check"), dict):
                chk = msg.meta["check"]
                outcome = chk.get("outcome", "")
                if outcome == "fumble":
                    setback = max(setback, 0.7)
                    exposure = max(exposure, 0.5)
                elif outcome == "failure":
                    setback = max(setback, 0.35)
                elif outcome in ("critical", "extreme"):
                    interference = max(interference, 0.25)
                    exposure = min(exposure, 0.05) if any(k in user_text for k in _STEALTH_WORDS) else exposure
                break

        # 若本轮补丁扣减主角 HP/SAN/HUM，轻微增加受挫信号
        if patch is not None:
            for sc in patch.sheet_changes:
                if sc.stat.upper() in ("HP", "SAN", "HUM") and str(sc.value).strip().startswith("-"):
                    setback = max(setback, 0.3)

        return TurnCouplingSignal(
            hero_exposure=exposure,
            hero_setback=setback,
            hero_interference=interference,
            time_cost=time_cost,
        )

    def step_turn(
        self,
        state: SessionState,
        patch: Optional[SessionPatch] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> List[ClockTickEvent]:
        if not state.adversary_enabled or not state.adversary_clocks:
            return []
        is_correction = parsed_input is not None and parsed_input.intent in ("correction", "ooc")
        updates = list(patch.adversary_updates) if (patch is not None and patch.adversary_updates) else None
        signal = self.compute_turn_signal(state, patch=patch, parsed_input=parsed_input)
        return self.engine.step_clocks(
            state.adversary_clocks,
            signal=signal,
            updates=updates,
            is_correction=is_correction,
        )

    def format_gm_context(
        self,
        state: SessionState,
        recent_ticks: Optional[List[ClockTickEvent]] = None,
    ) -> str:
        if not state.adversary_enabled or not state.adversary_clocks:
            return ""
        return self.engine.format_prompt_context(
            state.adversary_clocks,
            recent_ticks=recent_ticks,
            god_view=True,
        )
