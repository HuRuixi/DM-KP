"""写作助理 Agent 实现。包含理解、反馈、文生图、续写、优化等核心写作能力。"""

from typing import List, Literal, Optional

from .knowledge_graph import StoryKnowledgeGraph
from .llm_client import DeepSeekClient, LLMError
from .models import ContinuationResult, Event, ImagePrompt, Setting, Violation
from .validators import ValidatorPipeline, format_violations, make_validator_pipeline


FEEDBACK_SYSTEM_PROMPT = """你是一位资深出版编辑、世界观顾问和职业作家，性格直率、眼光毒辣。
你的任务是对用户提供的写作设定进行专业评审，要求：
1. 不要寒暄、不要泛泛夸奖，直接指出设定中的问题与风险。
2. 反馈必须具体、可操作，最好给出修改方向。
3. 按以下维度输出：世界观、人物、剧情逻辑、市场潜力、可改进点。
4. 每个维度下用 bullet point 列出，优先级从高到低。
5. 语言直白、专业，必要时可以尖锐，但要建设性。
"""

CONTINUATION_SYSTEM_PROMPT = """你是一位职业小说家，擅长根据已有设定和上下文续写故事。
你的续写必须：
1. 尊重已有设定和人物性格。
2. 保持叙事节奏，推动剧情发展。
3. 不要引入与已有世界观矛盾的元素。
4. 直接输出续写文本，不要加小标题或解释。
"""

OPTIMIZATION_SYSTEM_PROMPT = """你是一位资深小说编辑，专注于润色和优化已有文本。
你的优化必须：
1. 提升语言流畅度、画面感和节奏。
2. 保留原意和设定，不引入新矛盾。
3. 增强人物情绪与冲突张力。
4. 直接输出优化后的文本，不要加小标题或解释。
"""

REFINEMENT_SYSTEM_PROMPT = """你是职业小说家。请根据以下反馈修改故事段落，消除与设定的矛盾，同时保持文学性。

原始段落：
{original_text}

需要修正的问题：
{feedback}

请直接输出修改后的段落，不要解释。
"""

UNDERSTANDING_SYSTEM_PROMPT = """你是一位资深文学编辑和阅读理解专家。你的任务是阅读用户提供的文本，生成一份结构化的理解概括。

这份概括将被用户审阅并用于后续的创作辅助（如设定评价、文生图、优化、续写等），因此必须准确、全面且简洁。

请按以下格式用 Markdown 输出：

## 题材类型
（如：奇幻、科幻、悬疑、历史、都市等，1 句话）

## 核心设定/前提
（故事的世界观基础或核心假设，1-3 句话）

## 主要人物及关系
（列出关键角色及其关系，每人 1-2 句话）

## 关键事件/剧情走向
（已发生的重要事件或剧情推进方向，2-4 条要点）

## 情感基调/风格
（叙事调性，如：冷峻、温暖、紧张、哀伤等，1 句话）

## 核心矛盾/主题
（故事的主要张力或主题，1-2 句话）

要求：
1. 基于文本内容客观概括，不要推测或添加文本中没有的信息。
2. 如果文本内容不足，如实说明（如"文本较短，人物信息有限"）。
3. 不要寒暄，直接输出概括。
"""


def build_injection(
    reference: str = "",
    style: str = "",
    wiki: str = "",
    understanding: str = "",
) -> str:
    """构建上下文注入段（全项目统一），顺序：reference → style → wiki → understanding。"""
    section = ""
    if reference:
        section += f"{reference}\n\n"
    if style:
        section += f"{style}\n\n"
    if wiki:
        section += f"{wiki}\n\n"
    if understanding:
        section += f"【已确认的文本理解】\n{understanding}\n\n"
    return section


class UnderstandingAgent:
    """理解对齐 Agent：生成对文本的结构化理解概括，供用户审阅纠偏。"""

    def __init__(self, client: DeepSeekClient):
        self.client = client

    def run(self, text: str) -> str:
        """阅读文本并返回 Markdown 格式的理解概括。"""
        messages = [
            {"role": "system", "content": UNDERSTANDING_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"请阅读以下文本并生成理解概括：\n\n{text}",
            },
        ]
        return self.client.chat_completion(messages=messages, temperature=0.3)


class SettingFeedbackAgent:
    """设定反馈 Agent：给出坦率直白的专业建议。"""

    def __init__(self, client: DeepSeekClient):
        self.client = client

    def run(self, setting_text: str, understanding: str = "", reference: str = "", style: str = "") -> str:
        """对设定文本返回专业反馈。"""
        user_content = build_injection(reference=reference, style=style, understanding=understanding)
        user_content += f"请评审以下设定，并给出具体、坦率的反馈：\n\n{setting_text}"
        messages = [
            {"role": "system", "content": FEEDBACK_SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ]
        return self.client.chat_completion(messages=messages, temperature=0.7)


class ImagePromptTool:
    """根据设定描述生成文生图提示词的工具。"""

    IMAGE_TYPES = ["概念图", "角色", "场景", "氛围板"]
    TARGET_MODELS = ["midjourney", "gpt-image"]

    def __init__(self, client: DeepSeekClient):
        self.client = client

    def run(
        self,
        setting_text: str,
        image_type: Literal["概念图", "角色", "场景", "氛围板"] = "场景",
        target_model: Literal["midjourney", "gpt-image"] = "midjourney",
        count: int = 3,
    ) -> List[ImagePrompt]:
        """生成若干条图片提示词。"""
        model_notes = {
            "midjourney": (
                "使用 Midjourney 风格：用英文逗号分隔的关键词，包含主体、环境、光线、"
                "风格、情绪、画质等。可加入 --ar、--v 等参数。"
            ),
            "gpt-image": (
                "使用 GPT-Image 风格：用自然语言详细描述画面，可包含具体细节、构图、"
                "光影和情绪。"
            ),
        }

        messages = [
            {
                "role": "system",
                "content": (
                    f"你是一位专业的 AI 绘画提示词工程师。请根据用户提供的设定描述，"
                    f"生成 {count} 条用于 {target_model} 的 {image_type} 提示词。"
                    f"{model_notes[target_model]}"
                ),
            },
            {
                "role": "user",
                "content": (
                    f"请为以下设定生成 {image_type} 提示词：\n\n{setting_text}\n\n"
                    f"要求：\n"
                    f"1. 每条提示词都要紧扣设定，不要脱离原文。\n"
                    f"2. 输出为 JSON 列表，列表中每个元素包含 prompt、negative_prompt、"
                    f"aspect_ratio、style_notes 字段。\n"
                    f"3. 不要输出任何额外解释。"
                ),
            },
        ]

        raw_data = self.client.chat_completion_json(messages=messages, temperature=0.7)

        # JSON 解析失败：抛错而非把错误文本做成提示词
        if isinstance(raw_data, dict) and "error" in raw_data:
            raise LLMError(str(raw_data["error"]))

        prompts: List[ImagePrompt] = []
        if isinstance(raw_data, list):
            for item in raw_data:
                try:
                    prompts.append(ImagePrompt(**item))
                except Exception:
                    continue
        elif isinstance(raw_data, dict) and "prompts" in raw_data:
            for item in raw_data["prompts"]:
                try:
                    prompts.append(ImagePrompt(**item))
                except Exception:
                    continue
        else:
            # 兜底：如果 JSON 解析失败，生成一条简单提示词
            prompts.append(ImagePrompt(prompt=str(raw_data), target_model=target_model))

        # 确保每个提示词的 target_model 正确
        for p in prompts:
            p.target_model = target_model

        return prompts[:count]


class ImagePromptAgent:
    """文生图提示词生成 Agent。"""

    def __init__(self, client: DeepSeekClient):
        self.client = client
        self.tool = ImagePromptTool(client)

    def run(
        self,
        setting_text: str,
        image_type: str = "场景",
        target_model: str = "midjourney",
        count: int = 3,
        understanding: str = "",
        reference: str = "",
        style: str = "",
    ) -> List[ImagePrompt]:
        """生成图片提示词。"""
        # 参考原著、写作风格与理解概括统一拼接到设定文本前
        injection = build_injection(reference=reference, style=style, understanding=understanding)
        if injection:
            setting_text = injection + setting_text
        # 简单校验输入
        if image_type not in ImagePromptTool.IMAGE_TYPES:
            image_type = "场景"
        if target_model not in ImagePromptTool.TARGET_MODELS:
            target_model = "midjourney"
        return self.tool.run(
            setting_text=setting_text,
            image_type=image_type,  # type: ignore
            target_model=target_model,  # type: ignore
            count=count,
        )


def extract_setting(client: DeepSeekClient, context: str) -> Setting:
    """从上下文提取结构化设定。"""
    messages = [
        {
            "role": "system",
            "content": (
                "你是一位设定解析专家。请从以下故事文本中提取结构化设定信息，"
                "输出符合 JSON Schema 的对象，包含 title、genre、summary、world_rules、"
                "characters、locations、plot_outline 字段。"
            ),
        },
        {
            "role": "user",
            "content": f"请解析以下故事文本的设定：\n\n{context}",
        },
    ]
    setting = client.structured_output(messages, Setting, temperature=0.3)
    # 如果解析为空，至少保留原始文本作为 summary
    if not setting.summary and not setting.characters:
        setting.summary = context[:500]
    return setting


def extract_events(client: DeepSeekClient, context: str, setting: Setting) -> List[Event]:
    """从上下文提取事件列表。"""
    messages = [
        {
            "role": "system",
            "content": (
                "你是一位事件抽取专家。请从以下故事文本中提取关键事件，"
                "输出 JSON 列表，每个事件包含 description、chapter、time、location、"
                "participants、effects 字段。"
            ),
        },
        {
            "role": "user",
            "content": f"已知设定：\n{setting.summary}\n\n故事文本：\n{context}",
        },
    ]
    raw = client.chat_completion_json(messages=messages, temperature=0.3)
    events: List[Event] = []
    # 兼容列表输出与 {"events": [...]} 字典输出
    if isinstance(raw, dict):
        raw = raw.get("events", []) if "error" not in raw else []
    if isinstance(raw, list):
        for item in raw:
            try:
                events.append(Event(**item))
            except Exception:
                continue
    return events


def build_knowledge_graph(
    client: DeepSeekClient,
    context: str,
    world_wiki=None,
) -> StoryKnowledgeGraph:
    """从上下文构建知识图谱。

    若提供 world_wiki，以世界wiki KG 为基底，只提取事件追入
    （此时跳过 extract_setting，省一次 LLM 调用）；
    否则从零提取 Setting + Events。
    """
    if world_wiki is not None:
        setting = Setting(summary=context[:500])
        kg = world_wiki.to_knowledge_graph()
    else:
        setting = extract_setting(client, context)
        kg = StoryKnowledgeGraph.from_setting(setting)
    events = extract_events(client, context, setting)
    for event in events:
        kg.add_event(event)
    return kg


class ContinuationAgent:
    """自动续写 Agent，带符号逻辑校验与 Reflection 迭代修正。"""

    def __init__(
        self,
        client: DeepSeekClient,
        validator_pipeline: Optional[ValidatorPipeline] = None,
        max_iterations: int = 3,
        world_wiki=None,
    ):
        self.client = client
        self.world_wiki = world_wiki
        self.validator = validator_pipeline or make_validator_pipeline(world_wiki=world_wiki, client=client)
        self.max_iterations = max_iterations

    def _build_knowledge_graph(self, context: str) -> StoryKnowledgeGraph:
        """从上下文构建知识图谱。

        若 Agent 持有世界wiki，以 wiki KG 为基底，只提取事件追入；
        否则从零提取 Setting + Events。
        """
        return build_knowledge_graph(self.client, context, self.world_wiki)

    def _generate_text(
        self,
        context: str,
        task: str = "续写",
        system_prompt: str = CONTINUATION_SYSTEM_PROMPT,
        temperature: float = 0.8,
        understanding: str = "",
        reference: str = "",
        style: str = "",
    ) -> str:
        """生成续写或优化文本。"""
        task_desc = {
            "续写": "请根据上文续写下一段故事",
            "优化": "请优化以下文本",
        }.get(task, "请根据上文续写下一段故事")

        user_content = ""
        # 注入世界wiki摘要，保持设定一致
        wiki_digest = self.world_wiki.to_context() if self.world_wiki is not None else ""
        user_content += build_injection(reference=reference, style=style, wiki=wiki_digest, understanding=understanding)
        user_content += f"{task_desc}：\n\n{context}\n\n直接输出结果："

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]
        return self.client.chat_completion(messages=messages, temperature=temperature)

    def _reflect(self, kg: StoryKnowledgeGraph, text: str) -> List[Violation]:
        """基于知识图谱对生成文本进行反思校验。"""
        # 先从生成文本中提取事件并合并到临时图谱
        temp_kg = StoryKnowledgeGraph()
        temp_kg.merge(kg)

        try:
            setting = Setting(
                title="临时设定",
                summary="",
                world_rules=list(kg.rules),
                characters=list(kg.characters.values()),
                locations=list(kg.locations.values()),
            )
            new_events = extract_events(self.client, text, setting)
            for event in new_events:
                temp_kg.add_event(event)
        except Exception:
            pass

        # 运行符号逻辑校验器
        violations = self.validator.validate(temp_kg)
        return violations

    def run(
        self,
        context: str,
        task: str = "续写",
        system_prompt: Optional[str] = None,
        understanding: str = "",
        reference: str = "",
        style: str = "",
        temperature: float = 0.8,
    ) -> ContinuationResult:
        """执行续写/优化并返回带校验报告的结果。"""
        if system_prompt is None:
            system_prompt = (
                CONTINUATION_SYSTEM_PROMPT if task == "续写" else OPTIMIZATION_SYSTEM_PROMPT
            )

        # 1. 构建已有上下文的知识图谱
        kg = self._build_knowledge_graph(context)

        # 2. 生成初稿
        current_text = self._generate_text(
            context, task=task, system_prompt=system_prompt, temperature=temperature,
            understanding=understanding, reference=reference, style=style,
        )

        iterations = 1
        final_violations: List[Violation] = []

        # 3. Reflection 循环
        for _ in range(self.max_iterations):
            violations = self._reflect(kg, current_text)
            # 每轮都覆盖：修正干净后不再残留过期违规
            final_violations = violations
            if not violations:
                break

            # 若已到达最大迭代次数，不再修正
            if iterations >= self.max_iterations:
                break

            # 构造反馈文本
            feedback_text = format_violations(violations)

            # 4. 基于反馈精炼文本
            refine_messages = [
                {
                    "role": "user",
                    "content": REFINEMENT_SYSTEM_PROMPT.format(
                        original_text=current_text,
                        feedback=feedback_text,
                    ),
                },
            ]
            refined = self.client.chat_completion(
                messages=refine_messages,
                temperature=0.6,
            )
            current_text = refined
            iterations += 1

        return ContinuationResult(
            text=current_text,
            violations=final_violations,
            iterations=iterations,
            is_valid=not final_violations,
        )


class WritingOptimizer(ContinuationAgent):
    """写作优化 Agent，支持基于整篇文档上下文的段落优化。"""

    def run(
        self,
        selected_text: str,
        document_context: str = "",
        understanding: str = "",
        reference: str = "",
        style: str = "",
        temperature: float = 0.8,
    ) -> ContinuationResult:
        """优化选中段落，同时参考整篇文档上下文。

        Args:
            selected_text: 需要优化的段落。
            document_context: 完整文档上下文，用于抽取设定并校验一致性。
            understanding: 用户确认的文本理解概括，作为额外上下文。
            reference: 同人模式参考作品上下文，作为额外参考。
            style: 二重身写作风格上下文，作为风格模仿参考。
            temperature: 创意度。
        """
        # 将选中段落与上下文拼接后交给优化流程
        full_context = selected_text
        if document_context.strip():
            full_context = (
                f"【整篇文档上下文】\n{document_context}\n\n"
                f"【需要优化的段落】\n{selected_text}"
            )

        return super().run(
            context=full_context,
            task="优化",
            system_prompt=OPTIMIZATION_SYSTEM_PROMPT,
            understanding=understanding,
            reference=reference,
            style=style,
            temperature=temperature,
        )
