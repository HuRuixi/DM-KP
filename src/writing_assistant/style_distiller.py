"""二重身：将写作风格蒸馏为可复用的 skill。

提供两个组件：
1. DistillationAgent - 从文档蒸馏写作风格为 WritingStyleSkill
2. SkillStore        - 按作者持久化管理 skill 文件（data/styles/<author>.json）
"""

import json
import re
from pathlib import Path
from typing import List, Optional

from .llm_client import DeepSeekClient
from .models import WritingStyleSkill


DISTILL_SYSTEM_PROMPT = """你是一位资深的文学风格分析专家。请从用户提供的文本中蒸馏出该作者的写作风格特征，用于后续模仿创作。

请输出符合 JSON Schema 的对象，包含：
- author: 作者名（用户提供）
- style_summary: 风格总体描述（100字以内，概括整体风格）
- language_traits: 语言特征列表（用词偏好、修辞手法、意象等，3-6 条）
- narrative_prefs: 叙事偏好列表（人称、视角、节奏、详略等，3-6 条）
- sentence_rhythm: 句式节奏特征（长短句搭配、断句习惯等，1 句话）
- tone: 情感基调（如冷峻、温暖、诙谐、苍凉等，1 句话）
- vocabulary: 标志性词汇或句式列表（该作者高频或独特用法，3-8 个）
- exemplar_snippets: 风格示例片段列表（从原文摘录 2-4 段最能体现风格的句子/段落，原文照录）

要求：
1. 基于文本客观分析，不要套用通用修辞套话。
2. 特征要具体、可模仿，避免"文笔优美"这类空泛描述。
3. 示例片段必须来自原文。
"""


def _sanitize_filename(name: str) -> str:
    """将作者名转为安全的文件名（保留中文/字母数字，移除文件系统非法字符）。"""
    name = re.sub(r'[\\/:*?"<>|]', "", name).strip()
    return name or "unnamed"


class DistillationAgent:
    """从文档蒸馏写作风格为 WritingStyleSkill。"""

    def __init__(self, client: DeepSeekClient):
        self.client = client

    def distill(
        self,
        document_text: str,
        author: str,
        source_note: str = "",
    ) -> WritingStyleSkill:
        """蒸馏文档的写作风格。

        Args:
            document_text: 用于蒸馏风格的文本。
            author: 作者名（或"我的风格"等自定义标签）。
            source_note: 来源说明（文档名等），可选。
        """
        messages = [
            {"role": "system", "content": DISTILL_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"作者：{author}\n\n请从以下文本蒸馏写作风格：\n\n{document_text}",
            },
        ]
        skill = self.client.structured_output(messages, WritingStyleSkill, temperature=0.4)
        skill.author = author
        if source_note:
            skill.source_note = source_note
        return skill

    @staticmethod
    def to_context(skill: Optional[WritingStyleSkill]) -> str:
        """将 skill 格式化为可注入 prompt 的风格上下文；无则返回空串。"""
        if not skill or not skill.author:
            return ""
        parts = [f"【写作风格·{skill.author}】"]
        if skill.style_summary:
            parts.append(f"总体风格：{skill.style_summary}")
        if skill.language_traits:
            parts.append("语言特征：" + "；".join(skill.language_traits))
        if skill.narrative_prefs:
            parts.append("叙事偏好：" + "；".join(skill.narrative_prefs))
        if skill.sentence_rhythm:
            parts.append(f"句式节奏：{skill.sentence_rhythm}")
        if skill.tone:
            parts.append(f"情感基调：{skill.tone}")
        if skill.vocabulary:
            parts.append("标志用词/句式：" + "；".join(skill.vocabulary))
        if skill.exemplar_snippets:
            parts.append("风格示例：")
            for i, snip in enumerate(skill.exemplar_snippets, 1):
                parts.append(f"  ({i}) {snip}")
        return "\n".join(parts)


class SkillStore:
    """按作者持久化管理风格 skill 文件（data/styles/<author>.json）。"""

    def __init__(self, base_dir=None):
        if base_dir is None:
            base_dir = Path("data/styles")
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, author: str) -> Path:
        return self.base_dir / f"{_sanitize_filename(author)}.json"

    def list_authors(self) -> List[str]:
        """列出所有已蒸馏的作者名。"""
        return sorted(f.stem for f in self.base_dir.glob("*.json"))

    def load(self, author: str) -> Optional[WritingStyleSkill]:
        """加载指定作者的 skill；不存在返回 None。"""
        path = self._path(author)
        if not path.exists():
            return None
        try:
            return WritingStyleSkill(**json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            return None

    def save(self, skill: WritingStyleSkill) -> Path:
        """保存 skill（同作者覆盖）。"""
        path = self._path(skill.author)
        path.write_text(
            json.dumps(skill.model_dump(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path

    def delete(self, author: str) -> bool:
        """删除指定作者的 skill；返回是否实际删除。"""
        path = self._path(author)
        if path.exists():
            path.unlink()
            return True
        return False
