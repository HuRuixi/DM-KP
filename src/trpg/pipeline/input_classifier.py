"""玩家输入意图分类器（规则版默认实现，识别 OOC 与修正/纠偏指令）。"""

import re
from typing import Optional

from ..models import SessionState
from .interfaces import InputClassifier, ParsedPlayerInput

# 显式场外/修正前缀（大小写不敏感）
_OOC_PREFIX_RE = re.compile(
    r"^\s*(?:/(?:ooc|fix|correct|修正|纠正)|[\(\[（【]\s*(?:ooc|场外|修正|纠正)\s*[:：\]）】\)]*|\(\(|（（|(?:ooc|场外|修正|纠正)\s*[:：])\s*(.*)$",
    flags=re.IGNORECASE | re.DOTALL,
)

# 剥离尾部对应括号（如 `((我没死))` 或 `（OOC：改用侦查）`）
_TRAILING_PAIRS = (("((", "))"), ("（（", "））"), ("(", ")"), ("（", "）"), ("[", "]"), ("【", "】"))

# 自然语言纠错/规则修正句式
_CORRECTION_PATTERNS = (
    re.compile(r"(?:没有|不存在|没这个|哪有).{0,6}技能"),
    re.compile(r"虚空.{0,6}技能"),
    re.compile(r"技能.{0,4}(?:写错了|错了|不对|不存在)"),
    re.compile(r"(?:改用|换成|改为|应该用).{0,10}(?:检定|技能|属性|豁免)"),
    re.compile(r"(?:取消|不用|跳过|不要|撤回).{0,4}(?:检定|掷骰|投骰)"),
    re.compile(r"(?:扣错了|算错了|记错了|血量错了|san\s*错了|hp\s*错了|hum\s*错了|数值错了)", flags=re.I),
    re.compile(r"(?:我没死|还没死|并没有死|不该进入终局|撤销终局)"),
    re.compile(r"(?:时钟|倒计时|威胁|警觉|反派进度|暗流).{0,8}(?:太快|退回|降|重置|暂停|关闭|取消|错了)"),
    re.compile(r"(?:还没|并未|并没有).{0,6}(?:暴露|被发现|惊动)"),
    re.compile(r"(?:气氛|节奏|基调|氛围|压力|紧张度|轨迹).{0,8}(?:太紧|太快|太慢|太压抑|不对|错了|放缓|放松|轻松|平静|缓和|重置|清空|改)"),
    re.compile(r"(?:现在|其实|目前).{0,6}(?:很安全|已经安全|并无危险|没有危险)"),
    re.compile(r"(?:节拍器|相变|叙事压力|高潮|主线|收束|收尾).{0,8}(?:太早|太快|太急|不对|关闭|停用|禁用|重置|退回|缓一缓|先别)"),
    re.compile(r"(?:关闭|停用|禁用|重置|清空|归零).{0,6}(?:节拍器|相变|叙事压力)"),
    re.compile(r"(?:改判|重判|重新裁定|请修正|请纠正|帮我修正|帮我改)"),
)

_KEEP_CHECK_RE = re.compile(r"(?:保留|重新发起|改成|改用|换成).{0,6}检定")


class RuleBasedInputClassifier(InputClassifier):
    """基于显式前缀与中文纠错句式的输入意图分类器。"""

    upgrade_hint = "当前为规则匹配实现；可升级为小模型/LLM 语义意图分类器以识别更隐晦的场外修正。"

    def classify(
        self,
        text: str,
        state: SessionState,
        explicit_intent: Optional[str] = None,
    ) -> ParsedPlayerInput:
        raw = (text or "").strip()
        if not raw:
            return ParsedPlayerInput(raw_text="", intent="meta", clean_text="")

        notes = []
        # 显式通道（例如前端开启「修正/OOC」开关并发送 action.type == 'correct'）
        if explicit_intent in ("correction", "ooc"):
            clean = self._strip_prefix(raw)
            notes.append("玩家显式发起场外修正指令，优先绕过门禁并交给主持人纠偏。")
            return ParsedPlayerInput(
                raw_text=raw,
                intent="correction",
                clean_text=clean or raw,
                cancel_pending_checks=bool(state.pending_checks),
                reopen_if_ended=state.phase == "ended",
                notes=notes,
            )

        # 显式 OOC/修正前缀
        m_prefix = _OOC_PREFIX_RE.match(raw)
        if m_prefix:
            clean = self._strip_prefix(raw)
            notes.append("识别到 OOC/修正前缀，赋予最高通行权。")
            return ParsedPlayerInput(
                raw_text=raw,
                intent="correction",
                clean_text=clean or raw,
                cancel_pending_checks=bool(state.pending_checks),
                reopen_if_ended=state.phase == "ended",
                notes=notes,
            )

        # 自然语言规则/幻觉纠错识别
        for pat in _CORRECTION_PATTERNS:
            if pat.search(raw):
                cancel_checks = bool(state.pending_checks)
                notes.append("识别到玩家正在纠正技能/判定/数值或状态，自动按修正指令处理。")
                return ParsedPlayerInput(
                    raw_text=raw,
                    intent="correction",
                    clean_text=raw,
                    cancel_pending_checks=cancel_checks,
                    reopen_if_ended=state.phase == "ended",
                    notes=notes,
                )

        # 兜底：正常扮演/行动输入
        return ParsedPlayerInput(
            raw_text=raw,
            intent="in_character",
            clean_text=raw,
            cancel_pending_checks=False,
            reopen_if_ended=False,
        )

    def _strip_prefix(self, raw: str) -> str:
        s = raw.strip()
        for left, right in _TRAILING_PAIRS:
            if s.startswith(left) and s.endswith(right) and len(s) > len(left) + len(right):
                inner = s[len(left) : -len(right)].strip()
                inner = re.sub(r"^(?:ooc|场外|修正|纠正)\s*[:：]\s*", "", inner, flags=re.I)
                return inner.strip()
        m = _OOC_PREFIX_RE.match(s)
        if m and m.group(1):
            return m.group(1).strip().rstrip("）】)]")
        return s
