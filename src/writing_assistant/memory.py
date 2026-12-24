"""上下文记忆模块。

维护当前文档、选中段落、抽取的设定、知识图谱与操作历史，
支持序列化为 JSON 以实现跨会话恢复。
"""

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from .knowledge_graph import StoryKnowledgeGraph
from .models import Setting


class DocumentMemory:
    """文档与上下文记忆容器。"""

    DEFAULT_CONTEXT_WINDOW = 2000
    HISTORY_MAX = 200  # 操作历史滚动上限，超出丢弃最旧记录，防止无限膨胀

    def __init__(
        self,
        document_text: str = "",
        selected_text: str = "",
        extracted_setting: Optional[Setting] = None,
        knowledge_graph: Optional[StoryKnowledgeGraph] = None,
        history: Optional[List[Dict[str, Any]]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        understanding: str = "",
        understanding_doc_hash: str = "",
        world_wiki=None,
        reference_work=None,
        setting_text: str = "",
        adversary_enabled: bool = True,
        adversary_clocks: Optional[List[Any]] = None,
        trajectory_enabled: bool = True,
        pacer_enabled: bool = True,
        pacer_manual_s: Optional[float] = None,
    ):
        self.document_text: str = document_text
        self.selected_text: str = selected_text
        self.extracted_setting: Optional[Setting] = extracted_setting
        self.knowledge_graph: StoryKnowledgeGraph = knowledge_graph or StoryKnowledgeGraph()
        self.history: List[Dict[str, Any]] = history or []
        self.metadata: Dict[str, Any] = metadata or {
            "title": "未命名文档",
            "filename": "",
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
        }
        self.understanding: str = understanding
        self.understanding_doc_hash: str = understanding_doc_hash
        self.world_wiki = world_wiki  # 世界wiki独立于文档内容持久化
        self.reference_work = reference_work  # 同人模式参考作品，独立持久化
        self.setting_text: str = setting_text  # 设定文本（与主文本严格分流，独立持久化）
        self.adversary_enabled: bool = bool(adversary_enabled)
        self.adversary_clocks: List[Any] = list(adversary_clocks or [])  # List[AdversaryClock]
        self.trajectory_enabled: bool = bool(trajectory_enabled)  # Takens 低维状态轨迹开关（实时重算，不存陈旧缓存）
        self.pacer_enabled: bool = bool(pacer_enabled)  # 测试特性：相变节拍器开关
        self.pacer_manual_s: Optional[float] = (
            max(0.0, min(1.0, float(pacer_manual_s)))
            if pacer_manual_s is not None
            else None
        )

    def update_document(self, text: str, filename: str = "") -> None:
        """更新文档内容。当文档变化时，清空已抽取的设定与理解（下次需要时重新抽取）。"""
        self.document_text = text
        self.extracted_setting = None
        # 文档变化后知识图谱也需要重建，这里先清空
        self.knowledge_graph = StoryKnowledgeGraph()
        # 文档变化后理解概括也失效
        self.understanding = ""
        self.understanding_doc_hash = ""
        self.metadata["updated_at"] = datetime.now().isoformat()
        if filename:
            self.metadata["filename"] = filename
            self.metadata["title"] = Path(filename).stem

    def update_selected(self, text: str) -> None:
        """更新用户选中的段落。"""
        self.selected_text = text

    def update_setting_text(self, text: str) -> None:
        """更新设定文本（设定通道的唯一事实来源）。"""
        self.setting_text = text
        self.metadata["updated_at"] = datetime.now().isoformat()

    def update_setting(self, setting: Setting) -> None:
        """更新抽取的设定，并同步更新知识图谱中的规则与实体。"""
        self.extracted_setting = setting
        self.knowledge_graph = StoryKnowledgeGraph.from_setting(setting)

    def update_knowledge_graph(self, kg: StoryKnowledgeGraph) -> None:
        """直接更新知识图谱。"""
        self.knowledge_graph = kg

    def record(
        self,
        action: str,
        input_summary: str = "",
        output_summary: str = "",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """记录一次操作历史。"""
        self.history.append(
            {
                "action": action,
                "input_summary": input_summary,
                "output_summary": output_summary,
                "details": details or {},
                "timestamp": datetime.now().isoformat(),
            }
        )
        self.history = self.history[-self.HISTORY_MAX:]
        self.metadata["updated_at"] = datetime.now().isoformat()

    def get_context_for_continuation(self, max_chars: Optional[int] = None) -> str:
        """获取文档末尾上下文，用于续写。"""
        window = max_chars or self.DEFAULT_CONTEXT_WINDOW
        if len(self.document_text) <= window:
            return self.document_text
        # 尝试从窗口位置向后找到最近的段落开头
        start = len(self.document_text) - window
        next_newline = self.document_text.find("\n", start)
        if next_newline != -1:
            start = next_newline + 1
        return self.document_text[start:]

    def count_selection(self) -> int:
        """选中段落在文档中的出现次数（0 表示未找到）。"""
        if not self.selected_text:
            return 0
        return self.document_text.count(self.selected_text)

    def replace_selection(self, new_text: str) -> bool:
        """将文档中的选中段落替换为新文本。

        选中段落在文档中出现多次时拒绝替换（返回 False）——
        str.replace 的首次匹配会误改前面的同名段落，
        调用方可用 count_selection() 区分「未找到」与「多次匹配」并提示用户扩大选区。
        """
        if not self.selected_text or self.selected_text not in self.document_text:
            return False
        if self.count_selection() > 1:
            return False
        self.document_text = self.document_text.replace(
            self.selected_text, new_text, 1
        )
        self.selected_text = ""
        self.metadata["updated_at"] = datetime.now().isoformat()
        return True

    def append_text(self, text: str) -> None:
        """将文本追加到文档末尾。"""
        if not self.document_text.endswith("\n") and self.document_text:
            self.document_text += "\n\n"
        self.document_text += text
        self.metadata["updated_at"] = datetime.now().isoformat()

    def word_count(self) -> int:
        """返回文档字数（非空白字符数，中文友好）。"""
        return sum(1 for ch in self.document_text if not ch.isspace())

    def paragraph_count(self) -> int:
        """返回文档段落数（按空行分隔）。"""
        if not self.document_text.strip():
            return 0
        return len([b for b in self.document_text.split("\n\n") if b.strip()])

    def to_dict(self, exclude_wiki: bool = False) -> Dict[str, Any]:
        """序列化为字典。

        Args:
            exclude_wiki: 为 True 时不内嵌世界wiki（作品repo 场景 wiki 落 wiki/ 目录）。
        """
        return {
            "document_text": self.document_text,
            "selected_text": self.selected_text,
            "extracted_setting": (
                self.extracted_setting.model_dump() if self.extracted_setting else None
            ),
            "knowledge_graph": self.knowledge_graph.to_dict(),
            "history": self.history,
            "metadata": self.metadata,
            "understanding": self.understanding,
            "understanding_doc_hash": self.understanding_doc_hash,
            "world_wiki": (
                None if exclude_wiki
                else (self.world_wiki.to_dict() if self.world_wiki else None)
            ),
            "reference_work": self.reference_work.model_dump() if self.reference_work else None,
            "setting_text": self.setting_text,
            "adversary_enabled": self.adversary_enabled,
            "adversary_clocks": [
                c.model_dump() if hasattr(c, "model_dump") else c
                for c in (self.adversary_clocks or [])
            ],
            "trajectory_enabled": self.trajectory_enabled,
            "pacer_enabled": self.pacer_enabled,
            "pacer_manual_s": self.pacer_manual_s,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DocumentMemory":
        """从字典反序列化。"""
        setting = None
        if data.get("extracted_setting"):
            try:
                setting = Setting(**data["extracted_setting"])
            except Exception:
                setting = None

        # 知识图谱优先从序列化数据恢复（含事件）；缺失/损坏时回退到从设定重建
        kg = StoryKnowledgeGraph()
        if data.get("knowledge_graph"):
            try:
                kg = StoryKnowledgeGraph.from_dict(data["knowledge_graph"])
            except Exception:
                kg = StoryKnowledgeGraph.from_setting(setting) if setting else StoryKnowledgeGraph()
        elif setting:
            kg = StoryKnowledgeGraph.from_setting(setting)

        # 世界wiki反序列化；遇旧版世界书数据自动迁移
        world_wiki = None
        from .world_wiki import WorldWiki
        if data.get("world_wiki"):
            try:
                world_wiki = WorldWiki.from_dict(data["world_wiki"])
            except Exception:
                world_wiki = None
        elif data.get("world_book"):
            try:
                world_wiki = WorldWiki.from_legacy_world_book(data["world_book"])
            except Exception:
                world_wiki = None

        # 参考作品反序列化
        reference_work = None
        if data.get("reference_work"):
            try:
                from .models import ReferenceWork
                reference_work = ReferenceWork(**data["reference_work"])
            except Exception:
                reference_work = None

        # 耦合反派 / 势力时钟反序列化（向后兼容旧数据）
        adversary_clocks: List[Any] = []
        raw_clocks = data.get("adversary_clocks")
        if isinstance(raw_clocks, list):
            from .adversary import AdversaryClock
            for item in raw_clocks:
                if isinstance(item, dict) and item.get("name"):
                    try:
                        adversary_clocks.append(AdversaryClock(**item))
                    except Exception:
                        continue

        return cls(
            document_text=data.get("document_text", ""),
            selected_text=data.get("selected_text", ""),
            extracted_setting=setting,
            knowledge_graph=kg,
            history=data.get("history", []),
            metadata=data.get("metadata", {}),
            understanding=data.get("understanding", ""),
            understanding_doc_hash=data.get("understanding_doc_hash", ""),
            world_wiki=world_wiki,
            reference_work=reference_work,
            setting_text=data.get("setting_text", ""),
            adversary_enabled=bool(data.get("adversary_enabled", True)),
            adversary_clocks=adversary_clocks,
            trajectory_enabled=bool(data.get("trajectory_enabled", True)),
            pacer_enabled=bool(data.get("pacer_enabled", True)),
            pacer_manual_s=(
                float(data["pacer_manual_s"])
                if data.get("pacer_manual_s") is not None
                else None
            ),
        )

    def save(self, path: Union[str, Path]) -> None:
        """保存记忆到 JSON 文件。"""
        Path(path).write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, path: Union[str, Path]) -> "DocumentMemory":
        """从 JSON 文件加载记忆。"""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)
