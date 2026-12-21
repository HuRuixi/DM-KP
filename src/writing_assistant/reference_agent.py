"""同人模式：参考作品（原著）的检索与提炼。

ReferenceAgent 提供三种获取参考作品的方式：
1. retrieve(work_title) - 联网检索并提炼设定
2. extract(text)        - 从用户提供的文本提炼
3. to_context(reference) - 格式化为可注入 prompt 的上下文
"""

from typing import Optional

from .llm_client import DeepSeekClient
from .models import ReferenceWork
from .search_tool import SEARCH_ERROR_TITLE, WebSearchTool


REFERENCE_RETRIEVE_PROMPT = """你是一位资深作品研究助手。请基于提供的作品名和联网搜索结果，提炼该作品的设定概览。

请输出符合 JSON Schema 的对象，包含：
- title: 作品标题
- author: 作者或出处
- genre: 题材类型
- summary: 剧情梗概（200字以内）
- characters: 主要人物列表，每个含 name、species、status、abilities、aliases、affiliations、description
- world_rules: 世界观规则列表，每个含 description、scope、exceptions
- tone: 风格/情感基调（1 句话）

要求：
1. 基于搜索结果客观提炼，不要编造无法验证的信息。
2. 信息不足时对应字段留空。
"""

REFERENCE_EXTRACT_PROMPT = """你是一位资深作品研究助手。请从用户提供的文本中提炼该作品的设定概览。

请输出符合 JSON Schema 的对象，包含 title、author、genre、summary、characters、world_rules、tone 字段。
基于文本客观提炼，不要编造文本中不存在的信息。
"""


class ReferenceAgent:
    """检索并提炼参考作品（原著）设定。"""

    def __init__(
        self,
        client: DeepSeekClient,
        search_tool: Optional[WebSearchTool] = None,
    ):
        self.client = client
        self.search_tool = search_tool or WebSearchTool(max_results=5)

    def retrieve(self, work_title: str, hint: str = "") -> ReferenceWork:
        """联网检索作品并提炼成 ReferenceWork。

        Args:
            work_title: 原著标题。
            hint: 用户补充的提示（如作者、版本等），可选。
        """
        queries = [
            f"{work_title} 剧情 简介 主要人物",
            f"{work_title} 世界观 设定 规则",
        ]
        grouped = self.search_tool.search_multiple(queries)
        search_context = ""
        for q, results in grouped.items():
            search_context += f"\n\n### 搜索词：{q}\n"
            search_context += WebSearchTool.format_results(results)

        user_content = f"作品名：{work_title}"
        if hint:
            user_content += f"\n补充提示：{hint}"
        user_content += f"\n\n联网搜索结果：\n{search_context}\n\n请提炼该作品的设定概览。"

        messages = [
            {"role": "system", "content": REFERENCE_RETRIEVE_PROMPT},
            {"role": "user", "content": user_content},
        ]
        ref = self.client.structured_output(
            messages, ReferenceWork, temperature=0.4, max_tokens=8000
        )
        if not ref.title:
            ref.title = work_title
        # 收集有效来源链接（去重保序）
        sources = [
            r.get("href", "")
            for results in grouped.values()
            for r in results
            if r.get("href") and r.get("title") != SEARCH_ERROR_TITLE
        ]
        ref.sources = list(dict.fromkeys(sources))
        if self._lacks_content(ref):
            raise RuntimeError(
                "检索结果为空：模型未能从搜索结果中提炼出有效设定，请补充提示后重试。"
            )
        return ref

    def extract(self, text: str) -> ReferenceWork:
        """从用户提供的文本提炼 ReferenceWork。"""
        messages = [
            {"role": "system", "content": REFERENCE_EXTRACT_PROMPT},
            {"role": "user", "content": f"请从以下文本提炼作品设定：\n\n{text}"},
        ]
        ref = self.client.structured_output(
            messages, ReferenceWork, temperature=0.3, max_tokens=8000
        )
        if self._lacks_content(ref):
            raise RuntimeError("提炼结果为空：模型未能从文本中提炼出有效设定，请补充更详细的文本后重试。")
        return ref

    @staticmethod
    def _lacks_content(ref: ReferenceWork) -> bool:
        """判断提炼结果是否缺少实质内容（标题兜底不算内容）。"""
        return not (ref.summary or ref.characters or ref.world_rules)

    @staticmethod
    def to_context(reference: Optional[ReferenceWork]) -> str:
        """将 ReferenceWork 格式化为可注入 prompt 的上下文文本；无参考返回空串。"""
        if not reference or not reference.title:
            return ""
        parts = [f"【参考原著】{reference.title}"]
        if reference.author:
            parts.append(f"作者/出处：{reference.author}")
        if reference.genre:
            parts.append(f"题材：{reference.genre}")
        if reference.summary:
            parts.append(f"剧情梗概：{reference.summary}")
        if reference.characters:
            chars = "；".join(
                f"{c.name}（{c.species}，{c.status}）"
                + (f"：{c.description}" if c.description else "")
                for c in reference.characters
            )
            parts.append(f"主要人物：{chars}")
        if reference.world_rules:
            rules = "；".join(r.description for r in reference.world_rules)
            parts.append(f"世界观规则：{rules}")
        if reference.tone:
            parts.append(f"风格基调：{reference.tone}")
        return "\n".join(parts)
