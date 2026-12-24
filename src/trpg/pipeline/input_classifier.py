"""玩家输入意图分类器（规则版默认实现，识别 OOC 查询、修正纠偏与正常扮演输入）。"""

import re
from typing import Optional

from ..models import SessionState
from .interfaces import InputClassifier, ParsedPlayerInput

# 显式场外/修正前缀（大小写不敏感）
_OOC_PREFIX_RE = re.compile(
    r"^\s*(?:/(?:ooc|fix|correct|修正|纠正)|[\(\[（【]\s*(?:ooc|场外|修正|纠正)\s*[:：\]）】\)]*|\(\(|（（|(?:ooc|场外|修正|纠正)\s*[:：])\s*(.*)$",
    flags=re.IGNORECASE | re.DOTALL,
)

# 显式修正类前缀（明确要求纠错/改判而非一般场外提问）
_FIX_PREFIX_RE = re.compile(
    r"^\s*(?:/(?:fix|correct|修正|纠正)|[\(\[（【]\s*(?:修正|纠正)\s*[:：\]）】\)]*|(?:修正|纠正)\s*[:：])",
    flags=re.IGNORECASE,
)

# 剥离尾部对应括号（如 `((我没死))` 或 `（OOC：改用侦查）`）
_TRAILING_PAIRS = (("((", "))"), ("（（", "））"), ("(", ")"), ("（", "）"), ("[", "]"), ("【", "】"))

# 正常角色扮演对话/动作前导模式（用于防止普通 RP 台词误触发隐式 OOC）
_RP_DIALOGUE_OR_ACTION_RE = re.compile(
    r"^\s*(?:"
    r"[“\"「『]"
    r"|我(?:告诉|安慰|提醒|回答|解释|劝说|鼓励|安抚|叮嘱|低声说|小声说|大声说|轻声说|"
    r"对[^，。！？\n]{0,12}(?:说|道|喊|低声说|小声说|解释|安慰|提醒|回答|摇头|点头)|"
    r"向[^，。！？\n]{0,12}(?:说|道|喊|低声说|小声说|示意|点头|挥手|走去)|"
    r"朝[^，。！？\n]{0,12}(?:喊|说|看去|挥手|点头|开枪|走去)|"
    r"笑道|冷笑道|轻笑道|苦笑道|叹气|叹了口气|摇摇头|点点头|皱眉|沉默片刻|"
    r"拔出|抽出|举起|收起|拿起|放下|递给|推开|打开|关上|锁上|"
    r"走向|走近|走进|走出|跑向|绕过|蹲下|坐下|站起|躲进|"
    r"观察|检查|搜查|翻找|盯着|看着|打量|环顾)"
    r")"
)

# 成对台词引号检测（不含明确场外元指令词时视为角色发言）
_QUOTED_SPEECH_RE = re.compile(r"[“「『][^”」』]{2,}[”」』]")

# 显式元游戏/系统指代（出现此类词汇时，即使带引号/动作前导仍允许走纠偏判定）
_EXPLICIT_META_SIGNAL_RE = re.compile(
    r"(?:DM|KP|GM|主持人|系统|节拍器|相变|叙事压力|反派进度|时钟)",
    flags=re.IGNORECASE,
)

# 只读规则/状态提问句式（BUG-007 / DEF-003）
_OOC_QUERY_RE = re.compile(
    r"(?:只问规则|只问一下|请问规则|问一下规则|规则上|怎么算|怎么判|怎么计算|是什么规则|算什么规则|是不是|吗[？?]?$|[？?]$)"
)

# 明确修改/纠错/取消动词（出现则不应归类为只读 ooc_query）
_MUTATION_VERB_RE = re.compile(
    r"(?:改用|换成|改为|改成|扣错|算错|记错|写错|取消|撤回|重置|清空|归零|关闭|停用|禁用|我没死|还没死|并没有死|撤销终局|改判|重判|重新裁定|退回|降压|调整|暂停)"
)

# 自然语言纠错/规则修正句式（移除无锚定的 `(现在|其实|目前)...(很安全)` 误触发）
_CORRECTION_PATTERNS = (
    re.compile(r"(?:没有|不存在|没这个|哪有).{0,6}技能"),
    re.compile(r"虚空.{0,6}技能"),
    re.compile(r"技能.{0,4}(?:写错了|错了|不对|不存在)"),
    re.compile(r"(?:改用|换成|改为|应该用).{0,10}(?:检定|技能|属性|豁免)"),
    re.compile(r"(?:取消|不用|跳过|不要|撤回).{0,4}(?:检定|掷骰|投骰)"),
    re.compile(r"(?:扣错了|算错了|记错了|写错了|血量错了|san\s*错了|hp\s*错了|hum\s*错了|数值错了)", flags=re.I),
    re.compile(r"(?:我没死|还没死|并没有死|不该进入终局|撤销终局)"),
    re.compile(r"(?:时钟|倒计时|威胁|警觉|反派进度|暗流).{0,8}(?:太快|退回|降|重置|暂停|关闭|取消|错了)"),
    re.compile(r"(?:气氛|节奏|基调|氛围|压力|紧张度|轨迹).{0,8}(?:太紧|太快|太慢|太压抑|不对|错了|放缓|放松|轻松|平静|缓和|重置|清空|改)"),
    re.compile(r"(?:节拍器|相变|叙事压力|高潮|主线|收束|收尾).{0,8}(?:太早|太快|太急|不对|关闭|停用|禁用|重置|退回|缓一缓|先别)"),
    re.compile(r"(?:关闭|停用|禁用|重置|清空|归零).{0,6}(?:节拍器|相变|叙事压力|轨迹)"),
    re.compile(r"(?:改判|重判|重新裁定|请修正|请纠正|帮我修正|帮我改)"),
    re.compile(r"(?:DM|KP|GM|主持人|系统).{0,8}(?:错了|不对|误判|漏了|改判|重判|修正|纠正|回退|撤回)", flags=re.I),
)

# 保留检定指令（即使在修正回合中也不清空 pending_checks）
_KEEP_CHECK_RE = re.compile(
    r"(?:保留|重新发起|改成|改用|换成|别取消|不要取消|维持|不取消).{0,6}(?:检定|掷骰|投骰)"
)


def _is_roleplay_input(raw: str) -> bool:
    """判断无显式 OOC 前缀的输入是否为普通角色扮演台词或动作。"""
    if _EXPLICIT_META_SIGNAL_RE.search(raw):
        return False
    if _RP_DIALOGUE_OR_ACTION_RE.match(raw):
        return True
    if _QUOTED_SPEECH_RE.search(raw):
        return True
    return False


def _is_readonly_ooc_query(clean: str) -> bool:
    """判断显式 OOC 内容是否为不改动世界状态的只读规则/状态提问。"""
    text = (clean or "").strip()
    if not text:
        return False
    if _MUTATION_VERB_RE.search(text):
        return False
    if _OOC_QUERY_RE.search(text):
        return True
    if "保留检定" in text and not _MUTATION_VERB_RE.search(text):
        return True
    return False


class RuleBasedInputClassifier(InputClassifier):
    """基于显式前缀、RP 保护与中文纠错/提问句式的输入意图分类器。"""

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
        # 显式只读提问通道
        if explicit_intent == "ooc_query":
            clean = self._strip_prefix(raw)
            notes.append("玩家显式发起只读场外提问，保护当前世界状态与待检定不被修改。")
            return ParsedPlayerInput(
                raw_text=raw,
                intent="ooc_query",
                clean_text=clean or raw,
                cancel_pending_checks=False,
                preserve_world_state=True,
                reopen_if_ended=False,
                notes=notes,
            )

        # 显式通道（例如前端开启「修正/OOC」开关并发送 action.type == 'correct'）
        if explicit_intent in ("correction", "ooc"):
            clean = self._strip_prefix(raw)
            clean_text = clean or raw
            if explicit_intent == "ooc" and _is_readonly_ooc_query(clean_text):
                notes.append("识别到显式只读场外规则/状态提问，零修改保护当前世界状态与待检定。")
                return ParsedPlayerInput(
                    raw_text=raw,
                    intent="ooc_query",
                    clean_text=clean_text,
                    cancel_pending_checks=False,
                    preserve_world_state=True,
                    reopen_if_ended=False,
                    notes=notes,
                )
            keep_checks = bool(_KEEP_CHECK_RE.search(clean_text))
            notes.append("玩家显式发起场外修正指令，优先绕过门禁并交给主持人纠偏。")
            if keep_checks:
                notes.append("识别到保留/调整检定指令，保留现有待检定队列。")
            return ParsedPlayerInput(
                raw_text=raw,
                intent="correction",
                clean_text=clean_text,
                cancel_pending_checks=bool(state.pending_checks) and not keep_checks,
                reopen_if_ended=state.phase == "ended",
                notes=notes,
            )

        # 显式 OOC/修正前缀
        m_prefix = _OOC_PREFIX_RE.match(raw)
        if m_prefix:
            clean = self._strip_prefix(raw)
            clean_text = clean or raw
            is_fix_prefix = bool(_FIX_PREFIX_RE.match(raw))
            if not is_fix_prefix and _is_readonly_ooc_query(clean_text):
                notes.append("识别到只读 OOC 提问，绕过门禁但保持世界状态与待检定零修改。")
                return ParsedPlayerInput(
                    raw_text=raw,
                    intent="ooc_query",
                    clean_text=clean_text,
                    cancel_pending_checks=False,
                    preserve_world_state=True,
                    reopen_if_ended=False,
                    notes=notes,
                )
            keep_checks = bool(_KEEP_CHECK_RE.search(clean_text))
            notes.append("识别到 OOC/修正前缀，赋予最高通行权。")
            if keep_checks:
                notes.append("识别到保留/调整检定指令，不取消当前待检定。")
            return ParsedPlayerInput(
                raw_text=raw,
                intent="correction",
                clean_text=clean_text,
                cancel_pending_checks=bool(state.pending_checks) and not keep_checks,
                reopen_if_ended=state.phase == "ended",
                notes=notes,
            )

        # 角色扮演台词/动作保护：无显式 OOC 前缀时，普通 RP 对话不误判为场外修正（BUG-006）
        if _is_roleplay_input(raw):
            return ParsedPlayerInput(
                raw_text=raw,
                intent="in_character",
                clean_text=raw,
                cancel_pending_checks=False,
                preserve_world_state=False,
                reopen_if_ended=False,
            )

        # 自然语言规则/幻觉纠错识别
        for pat in _CORRECTION_PATTERNS:
            if pat.search(raw):
                keep_checks = bool(_KEEP_CHECK_RE.search(raw))
                notes.append("识别到玩家正在纠正技能/判定/数值或状态，自动按修正指令处理。")
                if keep_checks:
                    notes.append("识别到保留/调整检定指令，不取消当前待检定。")
                return ParsedPlayerInput(
                    raw_text=raw,
                    intent="correction",
                    clean_text=raw,
                    cancel_pending_checks=bool(state.pending_checks) and not keep_checks,
                    reopen_if_ended=state.phase == "ended",
                    notes=notes,
                )

        # 兜底：正常扮演/行动输入
        return ParsedPlayerInput(
            raw_text=raw,
            intent="in_character",
            clean_text=raw,
            cancel_pending_checks=False,
            preserve_world_state=False,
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
