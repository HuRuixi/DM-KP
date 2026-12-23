"""写作助理 Agent 包。

提供设定反馈、集群审议、文生图提示词、自动续写与写作优化、三智能体协作、
共创续写、世界wiki 维护与世界推演等功能，
并基于轻量级知识图谱与世界wiki 对故事合理性进行符号逻辑校验。
"""

from .llm_client import DeepSeekClient, LLMError
from .models import (
    Character,
    Event,
    Location,
    WorldRule,
    Setting,
    Violation,
    ImagePrompt,
    ContinuationResult,
    ResearchBrief,
    PlotOutline,
    RedteamIssue,
    RedteamReport,
    CollaborativeWritingResult,
    ReferenceWork,
    WritingStyleSkill,
    EditorReview,
    CouncilReport,
    CoCreationTurn,
    StateChange,
    SceneBeat,
    SceneBeatProposal,
    SimulationResult,
)
from .knowledge_graph import StoryKnowledgeGraph
from .validators import ValidatorPipeline, format_violations, make_validator_pipeline
from .agents import (
    ContinuationAgent,
    ImagePromptAgent,
    ImagePromptTool,
    SettingFeedbackAgent,
    UnderstandingAgent,
    WritingOptimizer,
    build_injection,
    build_knowledge_graph,
)
from .memory import DocumentMemory
from .docx_io import DocxIO
from .search_tool import SEARCH_ERROR_TITLE, WebSearchTool
from .collaborative_agents import (
    ResearchAgent,
    PlotAgent,
    LanguageAgent,
    RedteamAgent,
    CollaborativeWritingPipeline,
)
from .council_agents import EditorCouncilAgent
from .cocreation_agent import CoCreationSession
from .adversary import (
    MAX_ADVERSARY_CLOCKS,
    AdversaryClock,
    AdversaryDynamicsEngine,
    AdversaryUpdate,
    ClockTickEvent,
    CoupledMapAdversaryEngine,
    TurnCouplingSignal,
    seed_adversary_clocks,
)
from .trajectory import (
    ANTI_OVERCONSTRAINT_NOTE,
    DEFAULT_DELAY_WINDOW,
    MAX_OBSERVABLE_TRACE,
    DeterministicTakensObserver,
    ObservableSnapshot,
    TrajectoryObserver,
    build_prose_trajectory_context,
    is_pacing_override_text,
    score_text_signals,
    split_narrative_segments,
)
from .simulation_agent import WorldSimulationAgent, apply_state_changes
from .world_wiki import WIKI_CATEGORIES, WikiPage, WorldWiki
from .world_wiki_agent import LintIssue, LintReport, WikiUpdate, WorldWikiAgent
from .world_wiki_validators import WorldWikiRuleValidator, SettingConsistencyValidator
from .reference_agent import ReferenceAgent
from .style_distiller import DistillationAgent, SkillStore
from .work_store import WorkStore

__all__ = [
    "DeepSeekClient",
    "LLMError",
    "Character",
    "Event",
    "Location",
    "WorldRule",
    "Setting",
    "Violation",
    "ImagePrompt",
    "ContinuationResult",
    "ResearchBrief",
    "PlotOutline",
    "CollaborativeWritingResult",
    "StoryKnowledgeGraph",
    "ValidatorPipeline",
    "format_violations",
    "make_validator_pipeline",
    "ImagePromptTool",
    "SettingFeedbackAgent",
    "ImagePromptAgent",
    "ContinuationAgent",
    "WritingOptimizer",
    "UnderstandingAgent",
    "build_injection",
    "build_knowledge_graph",
    "DocumentMemory",
    "DocxIO",
    "SEARCH_ERROR_TITLE",
    "WebSearchTool",
    "ResearchAgent",
    "PlotAgent",
    "LanguageAgent",
    "RedteamAgent",
    "RedteamIssue",
    "RedteamReport",
    "CollaborativeWritingPipeline",
    "WorldWiki",
    "WikiPage",
    "WIKI_CATEGORIES",
    "WorldWikiAgent",
    "WikiUpdate",
    "LintIssue",
    "LintReport",
    "WorldWikiRuleValidator",
    "SettingConsistencyValidator",
    "ReferenceWork",
    "ReferenceAgent",
    "WritingStyleSkill",
    "DistillationAgent",
    "SkillStore",
    "WorkStore",
    "EditorReview",
    "CouncilReport",
    "EditorCouncilAgent",
    "CoCreationTurn",
    "CoCreationSession",
    "StateChange",
    "SceneBeat",
    "SceneBeatProposal",
    "SimulationResult",
    "WorldSimulationAgent",
    "apply_state_changes",
    "MAX_ADVERSARY_CLOCKS",
    "AdversaryClock",
    "AdversaryUpdate",
    "ClockTickEvent",
    "TurnCouplingSignal",
    "AdversaryDynamicsEngine",
    "CoupledMapAdversaryEngine",
    "seed_adversary_clocks",
    "ANTI_OVERCONSTRAINT_NOTE",
    "DEFAULT_DELAY_WINDOW",
    "MAX_OBSERVABLE_TRACE",
    "ObservableSnapshot",
    "TrajectoryObserver",
    "DeterministicTakensObserver",
    "split_narrative_segments",
    "is_pacing_override_text",
    "score_text_signals",
    "build_prose_trajectory_context",
]
