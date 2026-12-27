"""TRPG 架构管道抽象接口与传输模型。

对应目标架构图中的可插拔核心环节，每个抽象基类（ABC）均保留后续升级槽位：
- InputClassifier：输入意图识别与 OOC 修正解析（可升级为 LLM/分类器意图识别）
- WorldStateProjector：结构化世界状态投影（可升级为知识图谱/多维状态视图）
- DynamicWikiRetriever：世界 Wiki 动态检索（可升级为 Embedding 向量 + BM25 混合检索）
- LongTermMemoryRetriever：长期记忆检索（可升级为向量记忆库 / 时间衰减重排）
- MemoryMaintainer：历史记录与记忆维护（可升级为 LLM 事实/关系抽取器）
- ContextManager：上下文管理器与检查器（可升级为精确 tokenizer 预算与冲突修复器）
- StateChangeValidator：状态变更与检定校验器（可升级为符号逻辑 / KG 一致性校验器）
- CompanionScheduler：同伴发言调度器（可升级为 LLM 发言意愿打分与情绪驱动调度）
"""

import random
from abc import ABC, abstractmethod
from typing import Any, Dict, Iterator, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from writing_assistant import AdversaryUpdate

from ..models import (
    AssetUpdate,
    CharacterCard,
    CheckRequest,
    MemoryEntry,
    SceneInfo,
    SessionPatch,
    SessionState,
    SheetChange,
    StatePatch,
)

# -------------------- 管道传输数据模型 --------------------


class ParsedPlayerInput(BaseModel):
    """玩家输入分类结果。"""

    segments: List[dict] = Field(default_factory=list)
    paint: List[dict] = Field(default_factory=list)
    raw_text: str = ""
    intent: Literal["in_character", "correction", "ooc_query", "ooc", "meta"] = "in_character"
    clean_text: str = ""
    cancel_pending_checks: bool = False
    preserve_world_state: bool = False
    reopen_if_ended: bool = False
    notes: List[str] = Field(default_factory=list)


class StructuredWorldView(BaseModel):
    """从正式世界状态投影出的结构化世界状态视图。"""

    ruleset_id: str = "freeform"
    ruleset_name: str = ""
    gm_title: str = "主持人"
    phase: str = "idle"
    gate_mode: str = "soft"
    round: int = 0
    scene_text: str = ""
    pc_summary: str = ""
    pc_valid_skills: List[str] = Field(default_factory=list)
    party_summaries: List[str] = Field(default_factory=list)
    variables: Dict[str, Any] = Field(default_factory=dict)
    active_rules: List[str] = Field(default_factory=list)
    pending_checks_summary: List[str] = Field(default_factory=list)
    pacer_enabled: bool = True
    narrative_pressure_s: float = 0.18
    narrative_regime: str = "exploration"
    narrative_regime_label: str = "第一幕·稳态探索区"


class RetrievedWikiSnippet(BaseModel):
    """动态检索命中的世界 Wiki 条目片段。"""

    page_id: str = ""
    title: str = ""
    category: str = ""
    content: str = ""
    score: float = 0.0
    reason: str = ""


class RetrievedMemory(BaseModel):
    """检索命中的长期记忆片段。"""

    entry_id: str = ""
    kind: str = "event"
    content: str = ""
    score: float = 0.0
    source: Literal["memory_entry", "summary", "folded_history"] = "memory_entry"


class ContextSection(BaseModel):
    """装配后的单个上下文段落元数据（供检查器展示与预算裁剪）。"""

    key: str
    title: str
    role: Literal["system", "user"] = "system"
    content: str = ""
    chars: int = 0
    priority: int = 50
    truncated: bool = False
    redacted: bool = False
    source: str = ""


class ContextInspectionReport(BaseModel):
    """上下文检查器报告（发往前端前所有 redacted 段必须已脱敏）。"""

    total_chars: int = 0
    estimated_tokens: int = 0
    budget_chars: int = 12000
    sections: List[ContextSection] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    retrieved_wiki_titles: List[str] = Field(default_factory=list)
    retrieved_memory_count: int = 0
    recent_message_count: int = 0
    intent: str = "in_character"
    trimmed_sections: List[str] = Field(default_factory=list)

    def to_public_dict(self) -> Dict[str, Any]:
        """导出可安全落盘/下发前端的脱敏报告字典。"""
        safe_sections = []
        for sec in self.sections:
            d = sec.model_dump()
            if sec.redacted:
                d["content"] = "[已脱敏：仅主持人模型可见]"
            safe_sections.append(d)
        data = self.model_dump()
        data["sections"] = safe_sections
        return data


class ValidationIssue(BaseModel):
    """单条状态变更/检定校验记录。"""

    category: Literal[
        "check_request", "sheet_change", "state_change", "scene", "adversary_update", "asset_update"
    ]
    severity: Literal["corrected", "rejected", "warning"]
    message: str
    original: Any = None
    normalized: Any = None


class ValidationReport(BaseModel):
    """状态变更校验器输出的净化补丁与诊断报告。"""

    valid_checks: List[CheckRequest] = Field(default_factory=list)
    rejected_checks: List[CheckRequest] = Field(default_factory=list)
    needs_check_readjudication: bool = False
    valid_sheet_changes: List[SheetChange] = Field(default_factory=list)
    valid_state_changes: List[StatePatch] = Field(default_factory=list)
    valid_adversary_updates: List[AdversaryUpdate] = Field(default_factory=list)
    valid_asset_updates: List[AssetUpdate] = Field(default_factory=list)
    valid_scene: Optional[SceneInfo] = None
    issues: List[ValidationIssue] = Field(default_factory=list)

    def to_public_dict(self) -> Dict[str, Any]:
        """导出可落盘与下发前端的校验报告。"""
        return {
            "issue_count": len(self.issues),
            "corrected_count": sum(1 for i in self.issues if i.severity == "corrected"),
            "rejected_count": sum(1 for i in self.issues if i.severity == "rejected"),
            "warning_count": sum(1 for i in self.issues if i.severity == "warning"),
            "valid_check_count": len(self.valid_checks),
            "rejected_check_count": len(self.rejected_checks),
            "needs_check_readjudication": bool(self.needs_check_readjudication),
            "valid_sheet_change_count": len(self.valid_sheet_changes),
            "valid_state_change_count": len(self.valid_state_changes),
            "valid_adversary_update_count": len(self.valid_adversary_updates),
            "valid_asset_update_count": len(self.valid_asset_updates),
            "issues": [i.model_dump() for i in self.issues],
        }

    def summary_lines(self) -> List[str]:
        """返回可读的纠偏/拦截摘要行列表。"""
        label_map = {
            "corrected": "纠偏",
            "rejected": "拦截",
            "warning": "提醒",
        }
        return [f"[{label_map.get(i.severity, i.severity)}] {i.message}" for i in self.issues]


# -------------------- 八大可插拔环节抽象基类 --------------------


class InputClassifier(ABC):
    """玩家输入意图分类接口（可升级为 LLM 分类器）。"""

    upgrade_hint: str = "可替换为小模型/LLM 语义意图分类器，识别更细粒度的叙事/规则/纠偏指令。"

    @abstractmethod
    def classify(
        self,
        text: str,
        state: SessionState,
        explicit_intent: Optional[str] = None,
    ) -> ParsedPlayerInput:
        """解析玩家输入并判断是否属于场外（OOC）或修正指令。"""


class WorldStateProjector(ABC):
    """正式世界状态 -> 结构化世界状态视图投影接口。"""

    upgrade_hint: str = "可升级为基于知识图谱（KG）的关系网络与实体状态投影。"

    @abstractmethod
    def project(self, state: SessionState) -> StructuredWorldView:
        """生成面向模型与检查器的结构化世界状态摘要。"""


class DynamicWikiRetriever(ABC):
    """世界 Wiki 动态检索接口（可升级为 Embedding + BM25 混合检索）。"""

    upgrade_hint: str = "可替换为向量 Embedding + BM25 混合检索器并接入 Reranker 重排。"

    @abstractmethod
    def retrieve(
        self,
        state: SessionState,
        query: str,
        top_k: int = 4,
        max_chars: int = 1600,
    ) -> List[RetrievedWikiSnippet]:
        """按当前场景与玩家输入动态召回最相关的 Wiki 页面片段。"""


class LongTermMemoryRetriever(ABC):
    """长期记忆检索接口（可升级为向量记忆库与时间衰减评分）。"""

    upgrade_hint: str = "可替换为持久化向量记忆库并加入时间衰减、重要度与情绪加权。"

    @abstractmethod
    def retrieve(
        self,
        state: SessionState,
        query: str,
        top_k: int = 5,
        max_chars: int = 900,
    ) -> List[RetrievedMemory]:
        """从结构化记忆条目及折叠历史中召回与当前问题相关的记忆。"""


class MemoryMaintainer(ABC):
    """历史记录与记忆维护接口（可升级为 LLM 实体/事实增量抽取）。"""

    upgrade_hint: str = "可升级为基于 LLM 的结构化事实、关系变动与伏笔回收自动抽取器。"

    @abstractmethod
    def record_turn(
        self,
        state: SessionState,
        patch: Optional[SessionPatch] = None,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> List[MemoryEntry]:
        """沉淀本回合关键事实/线索/修正/重要检定结果到长期记忆。"""

    @abstractmethod
    def maintain_round(self, session: Any) -> Iterator[Dict[str, Any]]:
        """执行回合收尾的回合计数、Wiki 维护与滚动摘要折叠。"""


class ContextManager(ABC):
    """上下文管理器与上下文检查器接口。"""

    upgrade_hint: str = "可替换为精确 tokenizer（如 tiktoken）预算控制与 LLM 自动冲突消解器。"

    @abstractmethod
    def build_dm_context(
        self,
        state: SessionState,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> Tuple[List[dict], ContextInspectionReport]:
        """汇聚各路上下文并执行预算裁剪与健康检查，返回 (messages, 脱敏报告)。"""

    @abstractmethod
    def inspect(self, state: SessionState, query: str = "") -> ContextInspectionReport:
        """在不调用 LLM 的前提下生成当前会话的上下文检查报告。"""


class StateChangeValidator(ABC):
    """状态变更与检定校验接口（防幻觉核心闸门）。"""

    upgrade_hint: str = "可叠加写作引擎符号逻辑校验器（ValidatorPipeline）校验因果与世界硬规则。"

    @abstractmethod
    def validate_patch(
        self,
        state: SessionState,
        patch: SessionPatch,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> ValidationReport:
        """在写入正式世界状态或进入骰子引擎前校验/纠偏/拦截 DM 输出补丁。"""


class CompanionScheduler(ABC):
    """同伴发言调度接口（可升级为 LLM 发言意愿打分）。"""

    upgrade_hint: str = "可升级为轻量 LLM 发言意愿评估器，结合性格、动机与当前剧情张力决策。"

    @abstractmethod
    def select_speakers(
        self,
        state: SessionState,
        rng: random.Random,
        parsed_input: Optional[ParsedPlayerInput] = None,
    ) -> List[CharacterCard]:
        """决定本轮需要发言的同伴列表（允许返回空列表表示自然静默）。"""


# -------------------- 管道装配容器 --------------------


class TRPGPipeline:
    """可插拔跑团架构管道容器：聚合 11 个可独立替换升级的组件。"""

    def __init__(
        self,
        *,
        input_classifier: InputClassifier,
        world_projector: WorldStateProjector,
        wiki_retriever: DynamicWikiRetriever,
        memory_retriever: LongTermMemoryRetriever,
        memory_maintainer: MemoryMaintainer,
        context_manager: ContextManager,
        validator: StateChangeValidator,
        scheduler: CompanionScheduler,
        adversary_engine: Any = None,
        trajectory_observer: Any = None,
        phase_pacer: Any = None,
    ):
        self.input_classifier = input_classifier
        self.world_projector = world_projector
        self.wiki_retriever = wiki_retriever
        self.memory_retriever = memory_retriever
        self.memory_maintainer = memory_maintainer
        self.context_manager = context_manager
        self.validator = validator
        self.scheduler = scheduler
        if adversary_engine is None:
            from .adversary import DefaultAdversaryController

            adversary_engine = DefaultAdversaryController()
        self.adversary_engine = adversary_engine
        if trajectory_observer is None:
            from .trajectory import DefaultTrajectoryController

            trajectory_observer = DefaultTrajectoryController()
        self.trajectory_observer = trajectory_observer
        if phase_pacer is None:
            from .pacer import DefaultPhasePacerController

            phase_pacer = DefaultPhasePacerController()
        self.phase_pacer = phase_pacer

    @classmethod
    def default(cls) -> "TRPGPipeline":
        """构造默认离线可用、零第三方新增依赖的标准架构管道。"""
        from .adversary import DefaultAdversaryController
        from .context_manager import DefaultContextManager, DefaultWorldStateProjector
        from .input_classifier import RuleBasedInputClassifier
        from .pacer import DefaultPhasePacerController
        from .retrievers import (
            DefaultMemoryMaintainer,
            KeywordDynamicWikiRetriever,
            KeywordLongTermMemoryRetriever,
        )
        from .scheduler import DefaultCompanionScheduler
        from .trajectory import DefaultTrajectoryController
        from .validator import DefaultStateChangeValidator

        projector = DefaultWorldStateProjector()
        wiki_retriever = KeywordDynamicWikiRetriever()
        memory_retriever = KeywordLongTermMemoryRetriever()
        adversary_ctrl = DefaultAdversaryController()
        trajectory_ctrl = DefaultTrajectoryController()
        pacer_ctrl = DefaultPhasePacerController()
        context_manager = DefaultContextManager(
            world_projector=projector,
            wiki_retriever=wiki_retriever,
            memory_retriever=memory_retriever,
            adversary_engine=adversary_ctrl,
            trajectory_observer=trajectory_ctrl,
            phase_pacer=pacer_ctrl,
        )
        return cls(
            input_classifier=RuleBasedInputClassifier(),
            world_projector=projector,
            wiki_retriever=wiki_retriever,
            memory_retriever=memory_retriever,
            memory_maintainer=DefaultMemoryMaintainer(),
            context_manager=context_manager,
            validator=DefaultStateChangeValidator(),
            scheduler=DefaultCompanionScheduler(),
            adversary_engine=adversary_ctrl,
            trajectory_observer=trajectory_ctrl,
            phase_pacer=pacer_ctrl,
        )

    def describe(self) -> List[Dict[str, str]]:
        """返回各架构环节的接口基类、当前实现与后续升级方向说明。"""
        from .adversary import AdversaryController
        from .pacer import PhasePacerController
        from .trajectory import TrajectoryController

        items = [
            ("input_classifier", "玩家输入分类与 OOC 修正识别", InputClassifier, self.input_classifier),
            ("world_projector", "结构化世界状态投影", WorldStateProjector, self.world_projector),
            ("wiki_retriever", "世界 Wiki 动态检索", DynamicWikiRetriever, self.wiki_retriever),
            ("memory_retriever", "长期记忆检索", LongTermMemoryRetriever, self.memory_retriever),
            ("memory_maintainer", "历史记录与记忆维护", MemoryMaintainer, self.memory_maintainer),
            ("context_manager", "上下文管理器与检查器", ContextManager, self.context_manager),
            ("validator", "状态变更与检定校验", StateChangeValidator, self.validator),
            ("scheduler", "同伴发言调度", CompanionScheduler, self.scheduler),
            ("adversary_engine", "耦合反派 / 势力时钟引擎", AdversaryController, self.adversary_engine),
            ("trajectory_observer", "低维可观测量延迟状态轨迹", TrajectoryController, self.trajectory_observer),
            ("phase_pacer", "叙事压力 s 相变节拍器（测试特性）", PhasePacerController, self.phase_pacer),
        ]
        return [
            {
                "key": key,
                "name": name,
                "interface": iface.__name__,
                "implementation": type(impl).__name__,
                "upgrade_hint": getattr(impl, "upgrade_hint", getattr(iface, "upgrade_hint", "")),
            }
            for key, name, iface, impl in items
        ]
