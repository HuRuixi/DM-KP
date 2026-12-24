"""TRPG 可插拔架构管道包。"""

from .adversary import AdversaryController, DefaultAdversaryController
from .context_manager import (
    DEFAULT_CONTEXT_BUDGET,
    DM_SYSTEM_PROMPT,
    MAX_HISTORY_CHARS,
    STATE_MARKER,
    DefaultContextManager,
    DefaultWorldStateProjector,
)
from .input_classifier import RuleBasedInputClassifier
from .interfaces import (
    CompanionScheduler,
    ContextInspectionReport,
    ContextManager,
    ContextSection,
    DynamicWikiRetriever,
    InputClassifier,
    LongTermMemoryRetriever,
    MemoryMaintainer,
    ParsedPlayerInput,
    RetrievedMemory,
    RetrievedWikiSnippet,
    StateChangeValidator,
    StructuredWorldView,
    TRPGPipeline,
    ValidationIssue,
    ValidationReport,
    WorldStateProjector,
)
from .retrievers import (
    DefaultMemoryMaintainer,
    KeywordDynamicWikiRetriever,
    KeywordLongTermMemoryRetriever,
    extract_terms,
)
from .pacer import DefaultPhasePacerController, PhasePacerController
from .scheduler import DefaultCompanionScheduler
from .trajectory import DefaultTrajectoryController, TrajectoryController
from .validator import DefaultStateChangeValidator

__all__ = [
    "TRPGPipeline",
    "InputClassifier",
    "WorldStateProjector",
    "DynamicWikiRetriever",
    "LongTermMemoryRetriever",
    "MemoryMaintainer",
    "ContextManager",
    "StateChangeValidator",
    "CompanionScheduler",
    "ParsedPlayerInput",
    "StructuredWorldView",
    "RetrievedWikiSnippet",
    "RetrievedMemory",
    "ContextSection",
    "ContextInspectionReport",
    "ValidationIssue",
    "ValidationReport",
    "RuleBasedInputClassifier",
    "DefaultWorldStateProjector",
    "KeywordDynamicWikiRetriever",
    "KeywordLongTermMemoryRetriever",
    "DefaultMemoryMaintainer",
    "DefaultContextManager",
    "DefaultStateChangeValidator",
    "DefaultCompanionScheduler",
    "AdversaryController",
    "DefaultAdversaryController",
    "TrajectoryController",
    "DefaultTrajectoryController",
    "PhasePacerController",
    "DefaultPhasePacerController",
    "extract_terms",
    "DM_SYSTEM_PROMPT",
    "STATE_MARKER",
    "MAX_HISTORY_CHARS",
    "DEFAULT_CONTEXT_BUDGET",
]
