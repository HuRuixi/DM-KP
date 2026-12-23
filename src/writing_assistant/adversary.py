"""耦合反派 / 势力时钟动力学内核（Villain's Map）。

依据 Monteiro & Mustaro (2012) 耦合非线性差分映射思想，为 TRPG 跑团与写作工坊 Studio
提供统一的幕后对立势力/危机演化引擎，并内置四大防失控机制：
1. 无强制刷屏：无活跃时钟时 100% 静默；连续势能 charge 累积 + 跨格冷却 cooldown，
   仅在跨过离散刻度时发出温和环境侧面征兆提示，绝不强行让反派每轮跳脸。
2. 非门禁设计：时钟走满仅标记 status='climax' 并给出一次软性局势升级提示，
   绝不锁死输入框或强制宣判玩家失败。
3. 锚定注册制：仅从已有 Wiki / KG / 设定或用户手工添加中入库（上限 MAX_ADVERSARY_CLOCKS），
   严禁模型在回合补丁中凭空创建未登记势力。
4. OOC 修正优先 + TRPG 严密防剧透：修正回合绝不自动步进；to_public_dict() 严格剥离
   secret_agenda、escalation_effect 及未揭露时的真实 name。
"""

import uuid
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

MAX_ADVERSARY_CLOCKS = 3

# 识别敌对势力/危机源的确定性信号词（零幻觉种子提取用）
_ADVERSARY_SIGNALS = (
    "敌", "反派", "追捕", "追杀", "阴谋", "教团", "邪教", "密教", "帮派", "黑帮",
    "公司", "财团", "清道夫", "怪物", "古神", "诅咒", "瘟疫", "危机", "封锁",
    "黑手", "叛徒", "刺客", "悬赏", "通缉", "灭口", "袭击", "监视", "猎杀",
)

_CONFLICT_GOAL_SIGNALS = (
    "毁灭", "复仇", "杀", "夺取", "控制", "清除", "灭口", "封印", "篡夺", "献祭",
    "消灭", "抓捕", "追查", "阻止", "掩盖", "统治", "吞噬",
)


def _short_clock_id() -> str:
    return f"clk_{uuid.uuid4().hex[:8]}"


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


# -------------------- 数据模型 --------------------


class AdversaryClock(BaseModel):
    """单个幕后反派 / 敌对势力 / 危机倒计时时钟。"""

    id: str = Field(default_factory=_short_clock_id, description="时钟唯一短 ID")
    name: str = Field(..., description="势力或反派真实名称")
    public_alias: str = Field(default="暗处暗流", description="TRPG 未揭露真名前对玩家展示的代称")
    revealed: bool = Field(default=False, description="TRPG 中玩家是否已知晓该势力真名")
    goal: str = Field(default="", description="表面动向或当前阶段目标")
    secret_agenda: str = Field(default="", description="幕后真实阴谋（TRPG 前端严禁泄露）")
    progress: int = Field(default=0, ge=0, description="当前离散刻度进度")
    max_segments: int = Field(default=6, ge=2, le=12, description="总刻度数")
    charge: float = Field(default=0.0, ge=0.0, le=1.0, description="当前格内的连续累积势能")
    alertness: float = Field(default=0.2, ge=0.0, le=1.0, description="警觉度 / 耦合强度")
    initiative: float = Field(default=0.35, ge=0.05, le=1.0, description="基础推进速率（默认约 2–3 回合 1 格）")
    cooldown: int = Field(default=0, ge=0, description="跨格后的静默冷却回合数")
    status: Literal["active", "paused", "climax", "resolved"] = Field(
        default="active", description="时钟状态：active/paused/climax/resolved"
    )
    escalation_effect: str = Field(default="", description="满格时的软性局势升级描述（TRPG 不提前剧透）")
    public_omens: List[str] = Field(default_factory=list, description="可选各阶段对外可见的侧面征兆")
    last_public_omen: str = Field(default="", description="最近一次对外可见的侧面征兆")

    def clone(self) -> "AdversaryClock":
        """深拷贝单条时钟（供束搜索推演分支隔离）。"""
        return AdversaryClock(**self.model_dump())

    def alertness_label(self) -> str:
        """返回面向玩家/作者的脱敏警戒等级标签。"""
        if self.alertness >= 0.7:
            return "高"
        if self.alertness >= 0.35:
            return "中"
        return "低"

    def display_name(self) -> str:
        """TRPG 公开显示名：未揭露时只展示代称，绝不泄露真名。"""
        if self.revealed:
            return self.name
        return (self.public_alias or "").strip() or "未知暗流"

    def to_public_dict(self) -> Dict[str, Any]:
        """导出可安全下发给 TRPG 玩家前端的脱敏字典。

        严格剥离 secret_agenda、escalation_effect 及未揭露时的真实 name。
        """
        data: Dict[str, Any] = {
            "id": self.id,
            "display_name": self.display_name(),
            "revealed": self.revealed,
            "progress": self.progress,
            "max_segments": self.max_segments,
            "alertness_level": self.alertness_label(),
            "status": self.status,
            "last_public_omen": self.last_public_omen,
        }
        if self.revealed:
            data["name"] = self.name
            if self.goal:
                data["goal"] = self.goal
        return data

    def to_gm_line(self) -> str:
        """生成仅注入主持人 / 作者模型的幕后时钟摘要行。"""
        status_map = {
            "active": "活跃",
            "paused": "已暂停",
            "climax": "满格高潮（局势已升级，不直接判负）",
            "resolved": "已化解",
        }
        parts = [
            f"[{status_map.get(self.status, self.status)}] {self.name}"
            + (f"（对外代称：{self.public_alias}，尚未揭露）" if not self.revealed else "（已揭露）"),
            f"进度 {self.progress}/{self.max_segments}（势能 {self.charge:.2f}）",
            f"警觉 {self.alertness:.2f}({self.alertness_label()})",
        ]
        if self.cooldown > 0:
            parts.append(f"冷却 {self.cooldown} 轮")
        if self.goal:
            parts.append(f"表面目标：{self.goal}")
        if self.secret_agenda:
            parts.append(f"幕后阴谋：{self.secret_agenda}")
        if self.escalation_effect and self.status in ("active", "climax"):
            parts.append(f"满格升级：{self.escalation_effect}")
        return "- " + "｜".join(parts)


class AdversaryUpdate(BaseModel):
    """DM 或玩家修正指令产出的单条势力时钟补丁。"""

    name: str = Field(..., description="目标已登记时钟的 ID、真名或公开代称")
    progress_delta: int = Field(default=0, description="离散进度变化量")
    alertness_delta: float = Field(default=0.0, description="警觉度变化量")
    reveal: Optional[bool] = Field(default=None, description="是否将真名揭露给玩家")
    status: Optional[Literal["active", "paused", "climax", "resolved"]] = Field(
        default=None, description="可选状态切换"
    )
    omen: str = Field(default="", description="对外可见的侧面征兆（不含剧透）")
    reason: str = Field(default="", description="变更原因说明")


class ClockTickEvent(BaseModel):
    """单次步进中某条时钟跨过离散刻度产生的事件。"""

    clock_id: str
    name: str
    display_name: str
    old_progress: int
    new_progress: int
    max_segments: int
    alertness: float
    crossed_milestone: bool = False
    is_climax: bool = False
    public_omen: str = ""
    gm_directive: str = ""

    def to_public_dict(self) -> Dict[str, Any]:
        """导出可安全下发前端的脱敏征兆事件（不含 gm_directive 与未揭露真名）。"""
        return {
            "clock_id": self.clock_id,
            "display_name": self.display_name,
            "old_progress": self.old_progress,
            "new_progress": self.new_progress,
            "max_segments": self.max_segments,
            "alertness_level": "高" if self.alertness >= 0.7 else ("中" if self.alertness >= 0.35 else "低"),
            "crossed_milestone": self.crossed_milestone,
            "is_climax": self.is_climax,
            "public_omen": self.public_omen,
        }


class TurnCouplingSignal(BaseModel):
    """主角侧向反派动力学系统传导的耦合信号（对应 Monteiro 耦合方程输入）。"""

    hero_exposure: float = Field(default=0.1, ge=0.0, le=1.0, description="暴露度：战斗/喧哗升高，潜行成功为 0")
    hero_setback: float = Field(default=0.0, ge=0.0, le=1.0, description="受挫度：失败/大失败/受伤升高")
    hero_interference: float = Field(default=0.0, ge=0.0, le=1.0, description="主动反制/破坏敌方计划程度")
    time_cost: float = Field(default=1.0, ge=0.0, le=2.0, description="本轮时间消耗权重")


# -------------------- 可插拔抽象基类 --------------------


class AdversaryDynamicsEngine(ABC):
    """耦合反派 / 势力动力学引擎抽象基类（可升级为独立 LLM VillainAgent 博弈推演）。"""

    upgrade_hint: str = "当前为英雄-反派耦合非线性差分映射；可升级为独立多智能体 VillainAgent 博弈规划器。"

    @abstractmethod
    def step_clocks(
        self,
        clocks: List[AdversaryClock],
        signal: TurnCouplingSignal,
        updates: Optional[List[AdversaryUpdate]] = None,
        is_correction: bool = False,
    ) -> List[ClockTickEvent]:
        """推进一轮时钟并返回本轮跨过离散刻度的 ClockTickEvent 列表。"""

    @abstractmethod
    def format_prompt_context(
        self,
        clocks: List[AdversaryClock],
        recent_ticks: Optional[List[ClockTickEvent]] = None,
        god_view: bool = True,
    ) -> str:
        """格式化注入主持人/作者模型的幕后时钟上下文（无活跃时钟时返回空串）。"""


# -------------------- 默认实现：耦合非线性差分映射 --------------------


def find_matching_clock(clocks: List[AdversaryClock], query: str) -> Optional[AdversaryClock]:
    """按 ID / 真名 / 公开代称（或唯一子串）匹配已登记时钟，绝不虚空创建。"""
    q = (query or "").strip()
    if not q or not clocks:
        return None
    ql = q.lower()
    for clk in clocks:
        if clk.id.lower() == ql or clk.name.strip().lower() == ql:
            return clk
    for clk in clocks:
        if clk.public_alias and clk.public_alias.strip().lower() == ql:
            return clk
    # 唯一子串兜底
    hits = [
        clk
        for clk in clocks
        if (len(clk.name) >= 2 and (clk.name.lower() in ql or ql in clk.name.lower()))
        or (clk.public_alias and len(clk.public_alias) >= 2 and clk.public_alias.lower() in ql)
    ]
    if len(hits) == 1:
        return hits[0]
    return None


class CoupledMapAdversaryEngine(AdversaryDynamicsEngine):
    """默认耦合差分映射引擎：势能累积 + 警觉度耦合 + 跨格冷却 + OOC 冻结。"""

    upgrade_hint = "当前为非线性势能累积+冷却差分映射；可升级为独立多智能体 VillainAgent 博弈规划器。"

    def _pick_omen(self, clock: AdversaryClock, explicit_omen: str = "") -> str:
        if explicit_omen and explicit_omen.strip():
            return explicit_omen.strip()
        if clock.public_omens:
            idx = min(len(clock.public_omens) - 1, max(0, clock.progress - 1))
            if clock.public_omens[idx].strip():
                return clock.public_omens[idx].strip()
        if clock.progress >= clock.max_segments:
            return f"「{clock.display_name()}」的暗流已蓄势至临界点，局势进入新阶段。"
        return f"「{clock.display_name()}」的动向隐约推进（{clock.progress}/{clock.max_segments}）。"

    def step_clocks(
        self,
        clocks: List[AdversaryClock],
        signal: TurnCouplingSignal,
        updates: Optional[List[AdversaryUpdate]] = None,
        is_correction: bool = False,
    ) -> List[ClockTickEvent]:
        if not clocks:
            return []

        events: List[ClockTickEvent] = []
        updated_ids = set()
        explicit_omens: Dict[str, str] = {}

        # 1. 先应用已校验的显式补丁（修正或 DM 明确申报）
        for upd in updates or []:
            clk = find_matching_clock(clocks, upd.name)
            if clk is None:
                continue
            updated_ids.add(clk.id)
            old_p = clk.progress
            old_status = clk.status

            if upd.alertness_delta:
                clk.alertness = round(_clamp(clk.alertness + upd.alertness_delta, 0.05, 1.0), 3)
            if upd.progress_delta:
                clk.progress = int(_clamp(clk.progress + upd.progress_delta, 0, clk.max_segments))
                if upd.progress_delta < 0:
                    clk.charge = 0.0
                    # 回退时若原本处于 climax，自动恢复为 active
                    if clk.status == "climax" and clk.progress < clk.max_segments:
                        clk.status = "active"
            if upd.reveal is not None:
                clk.revealed = bool(upd.reveal)
            if upd.status is not None:
                clk.status = upd.status
            if upd.omen and upd.omen.strip():
                clean_omen = upd.omen.strip()
                explicit_omens[clk.id] = clean_omen
                clk.last_public_omen = clean_omen

            # 非修正回合若显式跨格且进入新刻度，记录事件并置冷却
            if not is_correction and clk.progress > old_p:
                is_climax = clk.progress >= clk.max_segments and old_status != "climax"
                if is_climax:
                    clk.status = "climax"
                clk.cooldown = max(clk.cooldown, 1)
                omen_text = self._pick_omen(clk, explicit_omens.get(clk.id, ""))
                clk.last_public_omen = omen_text
                events.append(
                    ClockTickEvent(
                        clock_id=clk.id,
                        name=clk.name,
                        display_name=clk.display_name(),
                        old_progress=old_p,
                        new_progress=clk.progress,
                        max_segments=clk.max_segments,
                        alertness=clk.alertness,
                        crossed_milestone=True,
                        is_climax=is_climax,
                        public_omen=omen_text,
                        gm_directive=(
                            f"势力「{clk.name}」满格进入局势升级（绝不直接判玩家失败），可温和展开：{clk.escalation_effect or clk.goal}"
                            if is_climax
                            else f"势力「{clk.name}」推进至 {clk.progress}/{clk.max_segments}，本轮或下轮可在环境细节中侧面暗示，勿强行跳脸。"
                        ),
                    )
                )

        # 2. OOC / 修正回合绝不自动推进反派势能
        if is_correction:
            return events

        # 3. 耦合非线性势能演化（仅针对 active 且本轮未显式跨格的时钟）
        for clk in clocks:
            if clk.status != "active":
                continue
            if clk.id in updated_ids and any(e.clock_id == clk.id for e in events):
                continue

            old_p = clk.progress
            # 警觉度衰减与主角暴露/受挫/反制耦合
            next_alert = (
                clk.alertness * 0.92
                + 0.28 * signal.hero_exposure
                + 0.18 * signal.hero_setback
                - 0.25 * signal.hero_interference
            )
            clk.alertness = round(_clamp(next_alert, 0.05, 1.0), 3)

            # 跨格冷却期内：仅微幅蓄能，严禁连续跳格刷屏
            if clk.cooldown > 0:
                clk.cooldown -= 1
                gentle = 0.2 * clk.initiative * signal.time_cost
                clk.charge = round(min(0.85, max(0.0, clk.charge + gentle - 0.2 * signal.hero_interference)), 3)
                continue

            # 连续势能步进
            delta_charge = (
                clk.initiative * (0.55 + 0.75 * clk.alertness) * signal.time_cost
                + 0.28 * signal.hero_setback
                - 0.35 * signal.hero_interference
            )
            new_charge = max(0.0, clk.charge + delta_charge)
            if new_charge >= 1.0 and clk.progress < clk.max_segments:
                clk.progress += 1
                clk.charge = 0.0
                clk.cooldown = 1  # 跨格后至少静默冷却 1 回合
                is_climax = clk.progress >= clk.max_segments
                if is_climax:
                    clk.status = "climax"
                omen_text = self._pick_omen(clk, explicit_omens.get(clk.id, ""))
                clk.last_public_omen = omen_text
                events.append(
                    ClockTickEvent(
                        clock_id=clk.id,
                        name=clk.name,
                        display_name=clk.display_name(),
                        old_progress=old_p,
                        new_progress=clk.progress,
                        max_segments=clk.max_segments,
                        alertness=clk.alertness,
                        crossed_milestone=True,
                        is_climax=is_climax,
                        public_omen=omen_text,
                        gm_directive=(
                            f"势力「{clk.name}」满格进入局势升级（绝不直接判玩家失败），可温和展开：{clk.escalation_effect or clk.goal}"
                            if is_climax
                            else f"势力「{clk.name}」推进至 {clk.progress}/{clk.max_segments}，仅在环境细节或传闻中侧面暗示，勿强行打断玩家。"
                        ),
                    )
                )
            else:
                clk.charge = round(min(0.99, new_charge), 3)

        return events

    def format_prompt_context(
        self,
        clocks: List[AdversaryClock],
        recent_ticks: Optional[List[ClockTickEvent]] = None,
        god_view: bool = True,
    ) -> str:
        relevant = [c for c in clocks if c.status in ("active", "climax")]
        if not relevant:
            return ""
        tick_map = {t.clock_id: t for t in (recent_ticks or []) if t.crossed_milestone}
        lines = []
        for clk in relevant:
            base = clk.to_gm_line() if god_view else (
                f"- {clk.display_name()}｜进度 {clk.progress}/{clk.max_segments}｜警戒 {clk.alertness_label()}"
            )
            tk = tick_map.get(clk.id)
            if tk is not None:
                base += f" 【⚡本轮推进：{tk.gm_directive or tk.public_omen}】"
            lines.append(base)
        guide = (
            "【幕后反派 / 势力耦合时钟（仅作暗流节奏参考，绝不向玩家剧透未揭露真名与幕后阴谋）】\n"
            + "\n".join(lines)
            + "\n防抢戏硬约束：仅当某时钟标记「⚡本轮推进」或主角正处于其势力范围内时，"
            "才通过环境细节、传闻或次要痕迹侧面体现暗流；严禁每轮强行让反派跳脸，"
            "满格仅代表局势升级，绝不直接宣判玩家失败或强制结束冒险。"
        )
        return guide


# -------------------- 零幻觉锚定种子提取 --------------------


def _has_any(text: str, signals: tuple) -> bool:
    return any(sig in text for sig in signals)


def seed_adversary_clocks(
    world_wiki: Any = None,
    kg: Any = None,
    scenario: str = "",
    secrets: str = "",
    max_clocks: int = MAX_ADVERSARY_CLOCKS,
) -> List[AdversaryClock]:
    """从已有 Wiki / KG / 设定中确定性提取最多 max_clocks 条敌对势力/危机时钟（绝不虚空编造）。"""
    limit = max(0, min(MAX_ADVERSARY_CLOCKS, max_clocks))
    if limit == 0:
        return []

    found: List[AdversaryClock] = []
    seen_names = set()
    secrets_text = (secrets or "").strip()

    def _try_add(name: str, goal: str, agenda: str, alias: str = "暗处暗流") -> None:
        if len(found) >= limit:
            return
        clean = (name or "").strip()
        if not clean or clean in seen_names:
            return
        seen_names.add(clean)
        found.append(
            AdversaryClock(
                name=clean,
                public_alias=alias,
                revealed=False,
                goal=(goal or "推进既定图谋")[:80],
                secret_agenda=(agenda or "")[:120],
                progress=0,
                max_segments=6,
                alertness=0.2,
                initiative=0.35,
            )
        )

    # 1. 优先从世界 Wiki 的「组织」与「角色」页面锚定
    if world_wiki is not None and hasattr(world_wiki, "pages"):
        for cat in ("组织", "角色"):
            pages = (
                world_wiki.pages_by_category(cat)
                if hasattr(world_wiki, "pages_by_category")
                else [p for p in world_wiki.pages if getattr(p, "category", "") == cat]
            )
            for page in pages:
                title = str(getattr(page, "title", "")).strip()
                content = str(getattr(page, "content", "")).strip()
                box = getattr(page, "infobox", {}) or {}
                blob = f"{title} {content} {box}"
                in_secrets = bool(secrets_text and len(title) >= 2 and title in secrets_text)
                if in_secrets or _has_any(blob, _ADVERSARY_SIGNALS):
                    first_line = next(
                        (ln.strip().lstrip("#").strip() for ln in content.splitlines() if ln.strip()),
                        "",
                    )
                    goals_val = box.get("goals")
                    goal_str = (
                        "；".join(str(g) for g in goals_val[:2])
                        if isinstance(goals_val, list) and goals_val
                        else first_line[:60]
                    )
                    alias = "潜藏势力" if cat == "组织" else "幕后黑影"
                    _try_add(title, goal_str, first_line[:100] if in_secrets else "", alias=alias)
                if len(found) >= limit:
                    return found

    # 2. 其次从 KnowledgeGraph 中具有冲突型目标的角色提取
    if kg is not None and hasattr(kg, "characters"):
        chars = kg.characters.values() if isinstance(kg.characters, dict) else []
        for ch in chars:
            status = getattr(ch, "status", "存活")
            if status in ("死亡", "失踪"):
                continue
            goals = list(getattr(ch, "goals", []) or [])
            desc = str(getattr(ch, "description", "") or "")
            if any(_has_any(str(g), _CONFLICT_GOAL_SIGNALS) for g in goals) or _has_any(
                desc, _ADVERSARY_SIGNALS
            ):
                _try_add(
                    getattr(ch, "name", ""),
                    "；".join(str(g) for g in goals[:2]) or desc[:60],
                    "",
                    alias="暗处对手",
                )
            if len(found) >= limit:
                return found

    return found
