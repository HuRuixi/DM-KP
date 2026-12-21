"""三智能体协作写作模块。

包含 ResearchAgent（调研）、PlotAgent（情节与风格）、LanguageAgent（语言润色）、
RedteamAgent（打回挑刺）以及 CollaborativeWritingPipeline（流水线编排）。
"""

from typing import List, Optional, Tuple

from .agents import REFINEMENT_SYSTEM_PROMPT, build_injection, build_knowledge_graph
from .llm_client import DeepSeekClient
from .models import (
    CollaborativeWritingResult,
    PlotOutline,
    RedteamReport,
    ResearchBrief,
    Violation,
)
from .search_tool import SEARCH_ERROR_TITLE, WebSearchTool
from .validators import ValidatorPipeline, format_violations, make_validator_pipeline


RESEARCH_SYSTEM_PROMPT = """你是一位专业的写作调研助手，擅长为小说创作检索并提供硬核现实知识与原型参考。
你的任务是基于故事上下文，生成简洁、准确、对写作有直接帮助的知识简报。
要求：
1. 提取与故事相关的现实原型、历史事件、专业知识。
2. 不要编造无法验证的信息；如果搜索结果不足，明确说明。
3. 输出内容要服务于情节与人物塑造，避免堆砌无关信息。
"""

PLOT_SYSTEM_PROMPT = """你是一位资深小说策划与编剧，专注于情节走向、节奏控制与风格编排。
你的任务是基于原文上下文和调研提供的知识简报，为下一段故事制定清晰的情节与风格纲要。
要求：
1. 情节走向要承接上文，自然推进冲突。
2. 风格编排要与原文调性一致（如悬疑、冷峻、奇幻等）。
3. 给出具体的场景节拍，而不仅是抽象建议。
4. 不要直接写完整小说段落，只输出纲要。
"""

PLOT_REWRITE_SYSTEM_PROMPT = """你是一位资深小说策划与编剧，专注于段落改写方案的制定。
你的任务是基于原文上下文、【需要改写的选中段落】和调研提供的知识简报，为「改写选中段落」制定清晰的改写纲要。
要求：
1. 这是改写任务，不是续写：不要规划后续新剧情，只针对选中段落本身。
2. 情节走向字段描述改写后的段落应如何重新呈现原有事件（视角、节奏、信息量的调整）。
3. 风格编排要与原文调性一致，并指出需要强化的表达方向。
4. 场景节拍覆盖选中段落的起承转合，用于指导逐拍重写。
5. 不要直接写完整小说段落，只输出纲要。
"""

LANGUAGE_SYSTEM_PROMPT = """你是一位语言打磨专家，负责将情节纲要转化为流畅、有画面感、情绪饱满的成文。
你的任务是基于原文上下文、知识简报和情节纲要，撰写可直接插入小说的段落。
要求：
1. 保持与原文一致的语言风格和节奏。
2. 自然衔接上文，不生硬引入新设定。
3. 充分利用知识简报中的现实原型，增强真实感。
4. 直接输出成文段落，不要包含小标题或解释。
"""

LANGUAGE_REWRITE_SYSTEM_PROMPT = """你是一位语言打磨专家，负责将改写纲要落实为高质量的成文段落。
你的任务是基于原文上下文、知识简报和改写纲要，重写【需要改写的选中段落】。
要求：
1. 这是改写任务，不是续写：只输出改写后的选中段落本身，不要续写后续情节。
2. 改写后的段落必须能直接替换原选中段落，与上下文自然衔接。
3. 保持与原文一致的语言风格和节奏，保留原文的关键情节信息与人物状态。
4. 充分利用知识简报中的现实原型，增强真实感。
5. 直接输出改写后的段落，不要包含小标题、原文对照或解释。
"""

REDTEAM_SYSTEM_PROMPT = """你是一位苛刻而专业的资深审稿人（红队），专责为小说成文挑刺。
你的任务是结合用户的打回意见，从逻辑、设定一致性、人物塑造、节奏、文风等维度审视成文，找出真实存在的问题并给出可执行的修改意见。
要求：
1. 优先回应用户的打回意见，逐条分析其指出的问题。
2. 同时主动挑出用户未提及的问题，但只挑有把握的真问题，不要为挑刺而挑刺。
3. 每条问题都要给出具体、可操作的修改建议，指明改哪里、怎么改。
4. 最后给出一份总体修改方案，供改稿人按图施工。
"""

REVISE_SYSTEM_PROMPT = """你是一位语言打磨专家，负责根据红队审稿意见修改小说成文。
要求：
1. 逐条落实审稿报告中的修改意见，消除被指出的问题。
2. 未被指出的部分尽量保持原样，避免全文重写导致风格漂移。
3. 保持与原文上下文一致的语言风格和节奏。
4. 直接输出修改后的成文段落，不要包含小标题、修改说明或前后对照。
"""


class ResearchAgent:
    """调研 Agent：联网搜索并提供知识简报。"""

    def __init__(self, client: DeepSeekClient, search_tool: Optional[WebSearchTool] = None):
        self.client = client
        self.search_tool = search_tool or WebSearchTool(max_results=5)

    def _extract_queries(self, context: str, user_queries: Optional[List[str]] = None) -> List[str]:
        """从上下文提取适合搜索的查询词。"""
        if user_queries:
            return user_queries

        messages = [
            {
                "role": "system",
                "content": (
                    "你是一位搜索词提炼专家。请根据以下小说上下文，提炼 2-4 个"
                    "适合用于 DuckDuckGo 搜索的查询词，用于获取现实原型与硬核知识。"
                    "只输出 JSON 字符串列表，不要任何解释。"
                ),
            },
            {"role": "user", "content": f"上下文：\n\n{context}\n\n请输出搜索词列表："},
        ]
        raw = self.client.chat_completion_json(messages=messages, temperature=0.5)
        if isinstance(raw, list):
            return [str(q).strip() for q in raw if str(q).strip()]
        if isinstance(raw, dict) and "queries" in raw:
            return [str(q).strip() for q in raw["queries"] if str(q).strip()]
        return ["故事背景 现实原型", "小说设定 相关知识"]

    def run(
        self,
        context: str,
        user_queries: Optional[List[str]] = None,
    ) -> ResearchBrief:
        """执行调研并返回知识简报。"""
        queries = self._extract_queries(context, user_queries=user_queries)
        grouped_results = self.search_tool.search_multiple(queries)

        # 检测联网搜索是否全部失败（全部为「搜索异常」条目）
        all_failed = bool(grouped_results) and all(
            r.get("title") == SEARCH_ERROR_TITLE or not r.get("href")
            for results in grouped_results.values()
            for r in results
        ) and any(grouped_results.values())

        # 构造搜索结果文本
        search_context = ""
        for q, results in grouped_results.items():
            search_context += f"\n\n### 搜索词：{q}\n"
            search_context += WebSearchTool.format_results(results)
        if all_failed:
            search_context = (
                "【注意】联网搜索全部失败（网络不可用），以下简报只能基于模型自身知识，"
                "未经检索验证，请在简报中明确说明这一点。\n" + search_context
            )

        messages = [
            {"role": "system", "content": RESEARCH_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"故事上下文：\n{context}\n\n"
                    f"联网搜索结果：\n{search_context}\n\n"
                    f"请基于以上信息生成知识简报。"
                ),
            },
        ]
        brief = self.client.structured_output(messages, ResearchBrief, temperature=0.4)
        brief.search_queries = queries
        return brief


class PlotAgent:
    """情节 Agent：基于调研结果与用户补充生成情节与风格纲要。"""

    def __init__(self, client: DeepSeekClient):
        self.client = client

    def run(
        self,
        context: str,
        research_brief: ResearchBrief,
        user_background: str = "",
        reference: str = "",
        style: str = "",
        mode: str = "continue",
        simulation: str = "",
    ) -> PlotOutline:
        """生成情节与风格纲要。

        Args:
            context: 原文上下文。
            research_brief: 调研知识简报。
            user_background: 用户在调研阶段编辑补充的背景说明。
            reference: 同人模式参考作品上下文。
            style: 二重身写作风格上下文。
            mode: continue（续写）或 rewrite（改写选中段落）。
            simulation: 世界推演轨迹文本（WorldSimulationAgent 产出），作为情节骨架参考。
        """
        facts_text = "\n".join(f"- {f}" for f in research_brief.facts)
        prototypes_text = "\n".join(f"- {p}" for p in research_brief.real_world_prototypes)

        user_section = ""
        if user_background:
            user_section = f"\n用户补充的背景说明：\n{user_background}\n"

        injection = build_injection(reference=reference, style=style)
        sim_section = ""
        if simulation:
            sim_section = (
                f"{simulation}\n"
                "以上轨迹是依世界观规则推演出的合理走向，可作情节骨架参考，可按需取舍。\n\n"
            )

        if mode == "rewrite":
            system_prompt = PLOT_REWRITE_SYSTEM_PROMPT
            instruction = "请生成针对选中段落的改写纲要。"
        else:
            system_prompt = PLOT_SYSTEM_PROMPT
            instruction = "请生成情节与风格纲要。"

        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": (
                    f"{injection}"
                    f"{sim_section}"
                    f"原文上下文：\n{context}\n\n"
                    f"调研主题：{research_brief.topic}\n"
                    f"硬核知识：\n{facts_text}\n\n"
                    f"现实原型：\n{prototypes_text}\n"
                    f"{user_section}\n"
                    f"{instruction}"
                ),
            },
        ]
        outline = self.client.structured_output(messages, PlotOutline, temperature=0.7)
        # 空纲要（LLM 输出残缺被容错为空模型）应显式抛错，而非静默展示空页面
        if not outline.plot_direction.strip() and not outline.scene_beats:
            raise RuntimeError("PlotAgent 输出为空：情节纲要生成失败，请重试。")
        return outline


class LanguageAgent:
    """语言 Agent：基于纲要与知识生成润色后的成文。"""

    def __init__(self, client: DeepSeekClient):
        self.client = client

    def run(
        self,
        context: str,
        research_brief: ResearchBrief,
        plot_outline: PlotOutline,
        user_plot_guidance: str = "",
        reference: str = "",
        style: str = "",
        mode: str = "continue",
    ) -> str:
        """生成最终成文。

        Args:
            context: 原文上下文。
            research_brief: 调研知识简报。
            plot_outline: 情节与风格纲要。
            user_plot_guidance: 用户在情节阶段编辑补充的情节导引。
            reference: 同人模式参考作品上下文。
            style: 二重身写作风格上下文。
            mode: continue（续写）或 rewrite（改写选中段落）。
        """
        facts_text = "\n".join(f"- {f}" for f in research_brief.facts)
        beats_text = "\n".join(f"- {b}" for b in plot_outline.scene_beats)

        guidance_section = ""
        if user_plot_guidance:
            guidance_section = f"\n用户补充的情节导引：\n{user_plot_guidance}\n"

        injection = build_injection(reference=reference, style=style)

        if mode == "rewrite":
            system_prompt = LANGUAGE_REWRITE_SYSTEM_PROMPT
            instruction = "请直接输出改写后的选中段落（仅该段落本身）："
            direction_label = "改写方向"
        else:
            system_prompt = LANGUAGE_SYSTEM_PROMPT
            instruction = "请直接撰写润色后的成文段落："
            direction_label = "情节走向"

        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": (
                    f"{injection}"
                    f"原文上下文：\n{context}\n\n"
                    f"调研主题：{research_brief.topic}\n"
                    f"硬核知识：\n{facts_text}\n\n"
                    f"{direction_label}：{plot_outline.plot_direction}\n"
                    f"风格编排：{plot_outline.style_notes}\n"
                    f"场景节拍：\n{beats_text}\n"
                    f"{guidance_section}\n"
                    f"{instruction}"
                ),
            },
        ]
        return self.client.chat_completion(messages=messages, temperature=0.8)

    def revise(
        self,
        context: str,
        draft: str,
        redteam_report: RedteamReport,
        user_feedback: str = "",
        reference: str = "",
        style: str = "",
    ) -> str:
        """按 Redteam 审稿意见修改成文。

        Args:
            context: 原文上下文。
            draft: 被打回的当前成文。
            redteam_report: RedteamAgent 的审稿报告。
            user_feedback: 用户的打回意见。
            reference: 同人模式参考作品上下文。
            style: 二重身写作风格上下文。
        """
        issues_text = "\n".join(
            f"- [{i.aspect}] {i.description}（建议：{i.suggestion}）"
            for i in redteam_report.issues
        ) or "（未列出具体问题）"

        injection = build_injection(reference=reference, style=style)

        messages = [
            {"role": "system", "content": REVISE_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"{injection}"
                    f"原文上下文：\n{context}\n\n"
                    f"当前成文：\n{draft}\n\n"
                    f"用户打回意见：\n{user_feedback or '（无）'}\n\n"
                    f"红队审稿报告：\n{issues_text}\n\n"
                    f"总体修改方案：\n{redteam_report.revision_plan or '（无）'}\n\n"
                    f"请按以上意见输出修改后的成文段落："
                ),
            },
        ]
        return self.client.chat_completion(messages=messages, temperature=0.7)


class RedteamAgent:
    """红队 Agent：结合用户打回意见为成文挑刺，输出审稿报告。"""

    def __init__(self, client: DeepSeekClient):
        self.client = client

    def run(
        self,
        context: str,
        draft: str,
        user_feedback: str = "",
        reference: str = "",
        style: str = "",
    ) -> RedteamReport:
        """审视成文并输出审稿报告。

        Args:
            context: 原文上下文。
            draft: 被打回的当前成文。
            user_feedback: 用户的打回意见（可留空，红队将自行挑刺）。
            reference: 同人模式参考作品上下文。
            style: 二重身写作风格上下文。
        """
        injection = build_injection(reference=reference, style=style)

        messages = [
            {"role": "system", "content": REDTEAM_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"{injection}"
                    f"原文上下文：\n{context}\n\n"
                    f"待审成文：\n{draft}\n\n"
                    f"用户打回意见：\n{user_feedback or '（无，请自行挑刺）'}\n\n"
                    f"请输出审稿报告。"
                ),
            },
        ]
        report = self.client.structured_output(messages, RedteamReport, temperature=0.4)
        report.user_feedback = user_feedback
        return report


class CollaborativeWritingPipeline:
    """三智能体协作写作流水线。"""

    def __init__(
        self,
        client: DeepSeekClient,
        validator_pipeline: Optional[ValidatorPipeline] = None,
        search_tool: Optional[WebSearchTool] = None,
        world_wiki=None,
    ):
        self.client = client
        self.world_wiki = world_wiki
        self.validator = validator_pipeline or make_validator_pipeline(world_wiki=world_wiki, client=client)
        self.research_agent = ResearchAgent(client, search_tool=search_tool)
        self.plot_agent = PlotAgent(client)
        self.language_agent = LanguageAgent(client)
        self.redteam_agent = RedteamAgent(client)

    def _validate_draft(self, context: str, draft: str) -> List[Violation]:
        """对最终成文进行符号逻辑校验：构建包含原文与草稿的知识图谱并运行校验管道。"""
        try:
            kg = build_knowledge_graph(
                self.client, context + "\n\n" + draft, self.world_wiki
            )
            return self.validator.validate(kg)
        except Exception:
            return []

    def _with_wiki_context(self, context: str) -> str:
        """在上下文前注入世界wiki摘要（仅用于情节/语言生成，不用于校验）。"""
        if self.world_wiki is None:
            return context
        digest = self.world_wiki.to_context()
        return f"{digest}\n\n{context}" if digest else context

    def run_research(
        self,
        context: str,
        user_queries: Optional[List[str]] = None,
    ) -> ResearchBrief:
        """阶段1：执行调研，返回知识简报。"""
        return self.research_agent.run(context, user_queries=user_queries)

    def run_plot(
        self,
        context: str,
        research_brief: ResearchBrief,
        user_background: str = "",
        reference: str = "",
        style: str = "",
        mode: str = "continue",
        simulation: str = "",
    ) -> PlotOutline:
        """阶段2：基于调研结果与用户背景补充，生成情节与风格纲要。"""
        return self.plot_agent.run(
            self._with_wiki_context(context), research_brief,
            user_background=user_background, reference=reference, style=style,
            mode=mode, simulation=simulation,
        )

    def run_language(
        self,
        context: str,
        research_brief: ResearchBrief,
        plot_outline: PlotOutline,
        user_plot_guidance: str = "",
        reference: str = "",
        style: str = "",
        mode: str = "continue",
    ) -> str:
        """阶段3：基于纲要与用户情节导引，生成最终成文。"""
        return self.language_agent.run(
            self._with_wiki_context(context), research_brief, plot_outline,
            user_plot_guidance=user_plot_guidance, reference=reference, style=style,
            mode=mode,
        )

    def run_redteam(
        self,
        context: str,
        draft: str,
        user_feedback: str = "",
        reference: str = "",
        style: str = "",
    ) -> RedteamReport:
        """阶段4a：Redteam 结合用户打回意见为成文挑刺（同样注入 wiki 摘要），输出审稿报告。"""
        return self.redteam_agent.run(
            self._with_wiki_context(context), draft,
            user_feedback=user_feedback, reference=reference, style=style,
        )

    def run_revise(
        self,
        context: str,
        draft: str,
        redteam_report: RedteamReport,
        user_feedback: str = "",
        reference: str = "",
        style: str = "",
    ) -> Tuple[str, List[Violation]]:
        """阶段4b：LanguageAgent 按 Redteam 意见修改成文，返回 (新成文, violations)。"""
        revised = self.language_agent.revise(
            self._with_wiki_context(context), draft, redteam_report,
            user_feedback=user_feedback, reference=reference, style=style,
        )
        violations = self._validate_draft(context, revised)
        return self._refine_if_violations(context, revised, violations)

    def _refine_if_violations(
        self,
        context: str,
        draft: str,
        violations: List[Violation],
    ) -> Tuple[str, List[Violation]]:
        """若存在违规则修正一次，返回 (修正后draft, 修正后violations)。"""
        if not violations:
            return draft, violations
        feedback_text = format_violations(violations)
        refine_messages = [
            {
                "role": "user",
                "content": REFINEMENT_SYSTEM_PROMPT.format(
                    original_text=draft,
                    feedback=feedback_text,
                ),
            },
        ]
        refined = self.client.chat_completion(messages=refine_messages, temperature=0.6)
        new_violations = self._validate_draft(context, refined)
        return refined, new_violations

    def run_from_plot(
        self,
        context: str,
        research_brief: ResearchBrief,
        plot_outline: PlotOutline,
        user_plot_guidance: str = "",
        reference: str = "",
        style: str = "",
        mode: str = "continue",
    ) -> CollaborativeWritingResult:
        """从已有的情节纲要出发，执行语言润色与校验（跳过调研和情节编排）。

        适用于用户在情节审阅阶段直接编辑了 PlotOutline 后的场景。
        """
        draft = self.run_language(
            context, research_brief, plot_outline,
            user_plot_guidance=user_plot_guidance, reference=reference, style=style,
            mode=mode,
        )
        violations = self._validate_draft(context, draft)
        draft, violations = self._refine_if_violations(context, draft, violations)

        return CollaborativeWritingResult(
            research_brief=research_brief,
            plot_outline=plot_outline,
            draft_text=draft,
            violations=violations,
            iterations=1,
            is_valid=not violations,
            user_plot_guidance=user_plot_guidance,
        )

    def run(
        self,
        context: str,
        user_queries: Optional[List[str]] = None,
        understanding: str = "",
        user_background: str = "",
        user_plot_guidance: str = "",
        reference: str = "",
        style: str = "",
        mode: str = "continue",
        simulation: str = "",
    ) -> CollaborativeWritingResult:
        """运行完整的三智能体协作流水线（含用户编辑输入）。"""
        # 如果有用户确认的理解概括，拼接到上下文前
        if understanding:
            context = f"【已确认的文本理解】\n{understanding}\n\n【原文上下文】\n{context}"

        # 阶段1：调研
        research_brief = self.run_research(context, user_queries=user_queries)

        # 阶段2：情节与风格编排（传入用户背景补充、参考作品、写作风格与推演轨迹）
        plot_outline = self.run_plot(
            context, research_brief,
            user_background=user_background, reference=reference, style=style,
            mode=mode, simulation=simulation,
        )

        # 阶段3：语言润色（传入用户情节导引、参考作品与写作风格）
        draft = self.run_language(
            context, research_brief, plot_outline,
            user_plot_guidance=user_plot_guidance, reference=reference, style=style,
            mode=mode,
        )

        # 阶段4：符号逻辑校验 + 修正
        violations = self._validate_draft(context, draft)
        draft, violations = self._refine_if_violations(context, draft, violations)

        return CollaborativeWritingResult(
            research_brief=research_brief,
            plot_outline=plot_outline,
            draft_text=draft,
            violations=violations,
            iterations=1,
            is_valid=not violations,
            user_background=user_background,
            user_plot_guidance=user_plot_guidance,
        )
