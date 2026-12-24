"""低维可观测量延迟状态轨迹（Takens Delay Trajectory）共享内核。

理论依据：Doxas et al. (2023)《Narrative as a Dynamical System》中的 Takens 延迟嵌入定理
与 Monteiro & Mustaro (2012) 的张力-介入度低维状态空间。

设计红线（避免过度约束、数值幻觉与用户修正被忽略）：
1. 零 LLM 输出负担：四元组 S(t) = (tension_s, involvement_x, location, mood) 100% 由
   Python 从已落地的公开状态与实际文本确定性计算，绝不要求 LLM 输出额外数值字段。
2. 仅作客观惯性观测，绝非硬性节奏指令：使用中性趋势词（温和爬坡 / 张力回落 / 平稳延续 /
   起伏波动），附带明确的反过度约束声明；步数不足 2 或开关关闭时 100% 静默返回空串。
3. 连接符统一使用虚线箭头 ``⇢``，绝不包含 ``→ 成功`` / ``→ 失败`` / ``检定结果`` 字样。
"""

import re
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from pydantic import BaseModel, Field

MAX_OBSERVABLE_TRACE = 20
DEFAULT_DELAY_WINDOW = 5

ANTI_OVERCONSTRAINT_NOTE = (
    "（注：以上仅为前几步的状态惯性观测，绝非硬性节奏指令；"
    "必须无条件优先服从玩家/作者当轮的行动意图、休整转换或修正指令，"
    "严禁为延续旧趋势而强行制造冲突或虚构设定。）"
)

# -------------------- 确定性词法与句法信号 --------------------

_TENSION_HIGH_TERMS: Tuple[str, ...] = (
    "危", "死", "血", "杀", "追", "逃", "炸", "伤", "裂", "警报",
    "怪物", "阴影", "枪", "刃", "恐惧", "崩溃", "倒计时", "陷阱", "嘶吼",
    "窒息", "失控", "暗流", "袭击", "包围", "尸", "惨叫", "剧痛", "毒",
    "疯狂", "黑影", "枪声", "爆炸", "紧逼", "围堵", "警觉", "敌", "怒吼",
    "燃烧", "坠落", "伏击", "撕裂", "压迫", "危机", "致命", "惊慌",
)

_TENSION_RELIEF_TERMS: Tuple[str, ...] = (
    "休息", "休整", "平静", "安全", "温和", "清晨", "微风", "茶", "酒馆",
    "喘息", "放松", "安宁", "包扎", "入睡", "散去", "平息", "日常", "微笑",
    "缓和", "温暖", "阳光", "安静", "宁静", "舒缓", "喝水", "聊天", "轻松",
    "撤离", "脱离危险", "平安", "恢复", "愈合", "轻笑", "咖啡", "旅馆",
)

_ACTIVE_AGENCY_TERMS: Tuple[str, ...] = (
    "决定", "冲", "拔", "挥", "质问", "破解", "撬", "潜入", "反击", "推开",
    "下令", "抓住", "追击", "谈判", "点火", "施法", "射击", "拒绝", "夺取",
    "打开", "砸", "闯", "调查", "搜索", "质询", "挟持", "部署", "拆解", "治疗",
    "呼喊", "说服", "欺骗", "攻击", "防御", "掩护", "跃", "夺", "翻", "启动",
)

_PASSIVE_OBSERVE_TERMS: Tuple[str, ...] = (
    "观察", "等待", "旁观", "倾听", "暗中", "犹豫", "停留", "沉默", "打量",
    "远远", "驻足", "张望", "思索", "观望", "迟疑", "屏息", "躲在", "蹲守",
    "静听", "徘徊", "听着", "看着",
)

_LOCATION_RE = re.compile(
    r"(?:在|来到|进入|回到|踏入|抵达|身处|走进)([\u4e00-\u9fa5]{2,8}"
    r"(?:室|厅|馆|巷|街|港|塔|堡|洞|林|庙|舱|站|楼|院|桥|岸|广场|仓库|实验室|走廊|甲板|诊所|教堂|灯塔|酒馆|公寓|地下室|码头|天台))"
)

_PACING_OVERRIDE_PATTERNS: Tuple[re.Pattern, ...] = (
    re.compile(r"(?:放缓|放松|舒缓|缓和|降下|压低).{0,6}(?:节奏|气氛|氛围|张力|紧张)"),
    re.compile(r"(?:转入|进入|改成|回到).{0,6}(?:日常|休整|休息|平静|轻松|安全)"),
    re.compile(r"(?:不要|别再|停止|避免).{0,6}(?:冲突|战斗|追逐|施压|危机)"),
    re.compile(r"(?:忽略|重置|清空|抹除).{0,6}(?:前面|之前|旧)?(?:节奏|气氛|惯性|轨迹|时序)"),
    re.compile(r"(?:没那么紧张|太紧张了|太压抑了|很安全|已经安全|并无危险|没有危险)"),
)


# -------------------- 可观测量数据模型 --------------------


class ObservableSnapshot(BaseModel):
    """单个时间步的低维状态观测四元组（仅含公开/非剧透信息）。"""

    step: int = Field(default=0, ge=0, description="步序号（回合号或段落/节拍序号）")
    tension_s: float = Field(
        default=0.28, ge=0.0, le=1.0, description="归一化压力/紧张度 s ∈ [0,1]"
    )
    involvement_x: float = Field(
        default=0.50,
        ge=0.0,
        le=1.0,
        description="主动介入度 x ∈ [0,1]（观望 -> 试探 -> 果断）",
    )
    location: str = Field(default="", description="公开空间锚点（不含剧透）")
    mood: str = Field(default="平稳", description="情绪/氛围极性简短标签")
    note: str = Field(default="", description="可选简短状态注记（如休整/玩家修正）")

    def clone(self) -> "ObservableSnapshot":
        """返回独立深拷贝。"""
        return self.model_copy(deep=True)


# -------------------- 文本切分与纠偏意图检测 --------------------


def split_narrative_segments(text: str, max_segments: int = 6) -> List[str]:
    """切分近期叙事文本块用于实时状态观测（最多保留末尾 max_segments 段）。"""
    raw = (text or "").strip()
    if not raw:
        return []
    blocks = [b.strip() for b in re.split(r"\n\s*\n", raw) if b.strip()]
    if len(blocks) == 1:
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if len(lines) >= 2:
            merged: List[str] = []
            buf = ""
            for ln in lines:
                buf = f"{buf}\n{ln}".strip() if buf else ln
                if len(buf) >= 40:
                    merged.append(buf)
                    buf = ""
            if buf:
                if merged and len(buf) < 20:
                    merged[-1] = f"{merged[-1]}\n{buf}"
                else:
                    merged.append(buf)
            if len(merged) >= 2:
                blocks = merged
    if max_segments > 0 and len(blocks) > max_segments:
        blocks = blocks[-max_segments:]
    return blocks


def is_pacing_override_text(text: str) -> bool:
    """判断用户输入/创作提示是否显式要求放缓、转折或重置节奏惯性。"""
    s = (text or "").strip()
    if not s:
        return False
    return any(pat.search(s) for pat in _PACING_OVERRIDE_PATTERNS)


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(value)))


def _count_hits(text: str, terms: Tuple[str, ...]) -> int:
    return sum(1 for term in terms if term in text)


def _infer_location(text: str, fallback: str = "") -> str:
    matches = _LOCATION_RE.findall(text or "")
    if matches:
        return str(matches[-1]).strip()[:12]
    return fallback


def _mood_from_state(tension_s: float, relief_hits: int, high_hits: int) -> str:
    if relief_hits > high_hits and tension_s < 0.36:
        return "舒缓"
    if tension_s < 0.30:
        return "平静"
    if tension_s < 0.52:
        return "悬疑"
    if tension_s < 0.75:
        return "紧绷"
    return "激昂"


def _agency_label(x: float) -> str:
    if x < 0.38:
        return "观望"
    if x < 0.65:
        return "试探"
    return "果断"


def _compress_consecutive(items: Sequence[str]) -> List[str]:
    out: List[str] = []
    for item in items:
        s = (item or "").strip()
        if not s:
            continue
        if not out or out[-1] != s:
            out.append(s)
    return out


def _trend_label(values: Sequence[float]) -> str:
    if len(values) < 2:
        return "平稳延续"
    delta_total = values[-1] - values[0]
    delta_last = values[-1] - values[-2]
    diffs = [values[i] - values[i - 1] for i in range(1, len(values))]
    sign_flips = sum(
        1
        for i in range(1, len(diffs))
        if diffs[i] * diffs[i - 1] < 0
        and abs(diffs[i]) >= 0.08
        and abs(diffs[i - 1]) >= 0.08
    )
    if delta_last <= -0.12 or (delta_total <= -0.10 and delta_last <= -0.02):
        return "张力回落"
    if delta_total >= 0.10 and delta_last > -0.06:
        return "温和爬坡"
    if sign_flips >= 1:
        return "起伏波动"
    return "平稳延续"


def score_text_signals(text: str) -> Dict[str, Any]:
    """从纯文本确定性提取紧张度、介入度、舒缓度与地点线索（供双端复用）。"""
    cleaned = (text or "").strip()
    if not cleaned:
        return {
            "raw_tension": 0.25,
            "raw_involvement": 0.45,
            "high_hits": 0,
            "relief_hits": 0,
            "active_hits": 0,
            "passive_hits": 0,
            "location": "",
        }
    high_hits = _count_hits(cleaned, _TENSION_HIGH_TERMS)
    relief_hits = _count_hits(cleaned, _TENSION_RELIEF_TERMS)
    active_hits = _count_hits(cleaned, _ACTIVE_AGENCY_TERMS)
    passive_hits = _count_hits(cleaned, _PASSIVE_OBSERVE_TERMS)

    excl = cleaned.count("!") + cleaned.count("！")
    quest = cleaned.count("?") + cleaned.count("？")
    ellip = cleaned.count("……") + cleaned.count("...")
    punct_boost = min(0.18, excl * 0.045 + quest * 0.02 + ellip * 0.02)

    # 短促分句比例反映紧迫节奏
    clauses = [c.strip() for c in re.split(r"[。！？；!?;]", cleaned) if c.strip()]
    avg_clause_len = (sum(len(c) for c in clauses) / len(clauses)) if clauses else len(cleaned)
    short_boost = 0.07 if (len(clauses) >= 3 and avg_clause_len <= 11) else 0.0

    # 紧张度：基础 0.28 + 危机词 + 急促度 - 舒缓词
    raw_s = 0.28 + min(0.55, high_hits * 0.14) + punct_boost + short_boost - min(0.26, relief_hits * 0.13)
    if relief_hits >= 2 and high_hits == 0:
        raw_s = min(raw_s, 0.20)
    raw_s = _clamp(raw_s, 0.08, 0.96)

    # 主动介入度：基础 0.48 + 主动动作词 - 观望词
    raw_x = 0.48 + min(0.42, active_hits * 0.13) - min(0.32, passive_hits * 0.12)
    raw_x = _clamp(raw_x, 0.15, 0.95)

    return {
        "raw_tension": raw_s,
        "raw_involvement": raw_x,
        "high_hits": high_hits,
        "relief_hits": relief_hits,
        "active_hits": active_hits,
        "passive_hits": passive_hits,
        "location": _infer_location(cleaned),
    }


# -------------------- 可插拔抽象基类与默认实现 --------------------


class TrajectoryObserver(ABC):
    """低维可观测量延迟状态轨迹观测器抽象接口。"""

    upgrade_hint: str = "可升级为轻量语义嵌入步长（ΔP）与局部内禀维度（Takens 嵌入维）观测器。"

    @abstractmethod
    def observe_text_segments(
        self,
        segments: List[str],
        window: int = DEFAULT_DELAY_WINDOW,
    ) -> List[ObservableSnapshot]:
        """从近期正文段落列表实时观测延迟状态轨迹（无陈旧缓存）。"""

    @abstractmethod
    def observe_beat(
        self,
        prev: Optional[ObservableSnapshot],
        beat: Any,
        step: int,
        active_clocks: Optional[List[Any]] = None,
    ) -> ObservableSnapshot:
        """从世界推演单个 SceneBeat 确定性推进下一步可观测量快照。"""

    @abstractmethod
    def format_delay_strip(
        self,
        snapshots: Sequence[ObservableSnapshot],
        window: int = DEFAULT_DELAY_WINDOW,
        header: str = "【近期叙事状态轨迹（Takens 延迟观测，仅供参考）】",
    ) -> str:
        """将延迟窗口内的快照压缩为紧凑时序条；步数 < 2 时必须返回空串。"""


class DeterministicTakensObserver(TrajectoryObserver):
    """纯 Python 确定性 Takens 延迟观测器（零 LLM 调用、零幻觉）。"""

    upgrade_hint: str = (
        "当前为词法/句法/资源占比的确定性低维观测器；"
        "可升级为轻量语义嵌入步长（ΔP）与局部内禀维度观测器。"
    )

    def observe_text_segments(
        self,
        segments: List[str],
        window: int = DEFAULT_DELAY_WINDOW,
    ) -> List[ObservableSnapshot]:
        cleaned = [s.strip() for s in (segments or []) if s and s.strip()]
        if not cleaned:
            return []
        if window > 0 and len(cleaned) > window + 2:
            cleaned = cleaned[-(window + 2) :]

        snaps: List[ObservableSnapshot] = []
        prev: Optional[ObservableSnapshot] = None
        for idx, seg in enumerate(cleaned, 1):
            sig = score_text_signals(seg)
            raw_s = sig["raw_tension"]
            raw_x = sig["raw_involvement"]
            relief_hits = sig["relief_hits"]
            high_hits = sig["high_hits"]

            if prev is None:
                s_val = raw_s
                x_val = raw_x
            else:
                # 舒缓/休整词显著命中时提高响应权重，保证转折灵敏回落不僵死
                alpha_s = 0.72 if (relief_hits > high_hits) else 0.58
                s_val = (1.0 - alpha_s) * prev.tension_s + alpha_s * raw_s
                x_val = 0.42 * prev.involvement_x + 0.58 * raw_x

            s_val = round(_clamp(s_val, 0.06, 0.98), 2)
            x_val = round(_clamp(x_val, 0.15, 0.95), 2)
            loc = sig["location"] or (prev.location if prev else "")
            mood = _mood_from_state(s_val, relief_hits, high_hits)
            note = "休整" if (relief_hits > high_hits and s_val < 0.35) else ""

            snap = ObservableSnapshot(
                step=idx,
                tension_s=s_val,
                involvement_x=x_val,
                location=loc,
                mood=mood,
                note=note,
            )
            snaps.append(snap)
            prev = snap
        return snaps

    def observe_beat(
        self,
        prev: Optional[ObservableSnapshot],
        beat: Any,
        step: int,
        active_clocks: Optional[List[Any]] = None,
    ) -> ObservableSnapshot:
        event = getattr(beat, "event", None)
        desc = getattr(event, "description", "") if event is not None else ""
        ev_loc = getattr(event, "location", "") if event is not None else ""
        dramatic_score = float(getattr(beat, "dramatic_score", 5.0) or 5.0)
        adv_move = str(getattr(beat, "adversary_move", "") or "").strip()

        sig = score_text_signals(desc)
        # 结合戏剧性评分与词法信号
        beat_s = 0.50 * _clamp(dramatic_score / 10.0, 0.1, 0.95) + 0.50 * sig["raw_tension"]
        if adv_move:
            beat_s += 0.06
        if active_clocks:
            ratios = []
            for clk in active_clocks:
                if getattr(clk, "status", "active") != "active":
                    continue
                max_seg = max(1, int(getattr(clk, "max_segments", 6) or 6))
                prog = float(getattr(clk, "progress", 0) or 0)
                ratios.append(_clamp(prog / max_seg))
            if ratios:
                beat_s += 0.10 * (sum(ratios) / len(ratios))
        if sig["relief_hits"] > sig["high_hits"]:
            beat_s -= 0.18

        if prev is None:
            s_val = beat_s
            x_val = sig["raw_involvement"]
        else:
            alpha = 0.70 if (sig["relief_hits"] > sig["high_hits"]) else 0.55
            s_val = (1.0 - alpha) * prev.tension_s + alpha * beat_s
            x_val = 0.45 * prev.involvement_x + 0.55 * sig["raw_involvement"]

        s_val = round(_clamp(s_val, 0.06, 0.98), 2)
        x_val = round(_clamp(x_val, 0.15, 0.95), 2)
        location = (ev_loc or "").strip() or sig["location"] or (prev.location if prev else "")
        mood = _mood_from_state(s_val, sig["relief_hits"], sig["high_hits"])
        note = "休整" if (sig["relief_hits"] > sig["high_hits"] and s_val < 0.35) else ""
        return ObservableSnapshot(
            step=max(0, int(step)),
            tension_s=s_val,
            involvement_x=x_val,
            location=location[:12],
            mood=mood,
            note=note,
        )

    def format_delay_strip(
        self,
        snapshots: Sequence[ObservableSnapshot],
        window: int = DEFAULT_DELAY_WINDOW,
        header: str = "【近期叙事状态轨迹（Takens 延迟观测，仅供参考）】",
    ) -> str:
        tail = list(snapshots[-max(2, window) :])
        if len(tail) < 2:
            return ""

        s_vals = [float(sn.tension_s) for sn in tail]
        s_str = "⇢".join(f"{v:.2f}" for v in s_vals)
        trend = _trend_label(s_vals)
        x_str = "⇢".join(f"{_agency_label(sn.involvement_x)}({sn.involvement_x:.2f})" for sn in tail)

        parts = [
            f"压力s: {s_str}（{trend}）",
            f"介入x: {x_str}",
        ]
        locs = _compress_consecutive([sn.location for sn in tail if (sn.location or "").strip()])
        if locs:
            parts.append("场景: " + "⇢".join(locs))
        moods = _compress_consecutive([sn.mood for sn in tail if (sn.mood or "").strip()])
        if moods:
            parts.append("基调: " + "⇢".join(moods))

        strip_line = " | ".join(parts)
        return f"{header}\n{strip_line}\n{ANTI_OVERCONSTRAINT_NOTE}"


def build_prose_trajectory_context(
    text_or_segments: Union[str, Sequence[str]],
    enabled: bool = True,
    override_hint: str = "",
    window: int = DEFAULT_DELAY_WINDOW,
    observer: Optional[TrajectoryObserver] = None,
) -> str:
    """便捷函数：实时观测正文/共创片段并返回可注入 prompt 的延迟时序条。

    当开关关闭、作者明确提出节奏转向/修正意图，或片段不足 2 段时返回空字符串。
    """
    if not enabled:
        return ""
    if override_hint and is_pacing_override_text(override_hint):
        return ""
    if isinstance(text_or_segments, str):
        segments = split_narrative_segments(text_or_segments, max_segments=max(6, window + 1))
    else:
        segments = [s.strip() for s in text_or_segments if s and s.strip()]
    if len(segments) < 2:
        return ""
    obs = observer or DeterministicTakensObserver()
    snaps = obs.observe_text_segments(segments, window=window)
    return obs.format_delay_strip(snaps, window=window)
