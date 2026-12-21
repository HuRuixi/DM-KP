"""集群审议模块。

多位「编辑 Agent」从不同角度并行审阅文本，再由聚合 Agent（主编）
综合输出一份 CouncilReport。报告中的 revision_guidance 可缓存，
作为后续协作改写等功能的改写指导注入。
"""

from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional, Tuple

from .agents import build_injection
from .llm_client import DeepSeekClient
from .models import CouncilReport, EditorReview


# (角色, 审阅角度, 职责描述)
EDITOR_ROLES: List[Tuple[str, str, str]] = [
    ("情节结构编辑", "情节与结构", "审视情节推进是否合理、结构是否完整、冲突与高潮的安排是否有效。"),
    ("人物塑造编辑", "人物塑造", "审视人物动机是否可信、性格是否一致、对话是否符合人物身份、成长弧线是否清晰。"),
    ("文风语言编辑", "文风与语言", "审视语言是否流畅、句式是否单调、描写是否有画面感、用词是否精准、风格是否统一。"),
    ("设定一致性编辑", "设定一致性", "审视世界观规则、角色能力与状态、时间线是否自洽，有无前后矛盾。"),
    ("节奏张力编辑", "节奏与张力", "审视叙事节奏是否拖沓或仓促、信息释放是否得当、悬念与张力是否足够吸引读者。"),
]

EDITOR_SYSTEM_TEMPLATE = """你是一位资深{role}，是小说编辑审议集群的一员，专责从「{aspect}」角度审阅文本。
你的任务：{focus}
要求：
1. 只从你自己的专业角度评价，不要泛谈其他维度。
2. 指出真实存在的优点与问题；每条问题给出具体、可操作的修改建议，指明改哪里、怎么改。
3. 评价务必坦率专业，不吹捧、不为挑刺而挑刺。
4. 评分 1-10，10 为最佳。"""

AGGREGATOR_SYSTEM_PROMPT = """你是小说编辑审议集群的主编（聚合者）。多位专业编辑已从不同角度审阅了同一篇文本。
你的任务是综合所有编辑的审阅意见，输出一份综合评价报告。
要求：
1. 总结整体评价与综合评分（1-10），综合评分应反映各编辑评分的整体水平而非简单平均。
2. 提炼跨编辑共识的关键优点；将各编辑指出的问题去重合并，按重要程度排序为最需优先解决的问题清单。
3. 输出一份具体的「改写指导」：面向改稿人的可执行清单，指明改哪里、怎么改、按什么顺序改，
   使其可直接作为后续改写任务的输入。
4. 不要复述每位编辑的原话，要做真正的综合与取舍。"""


class EditorCouncilAgent:
    """集群审议 Agent：多编辑并行审阅 + 主编聚合输出综合评价报告。"""

    def __init__(
        self,
        client: DeepSeekClient,
        editors: Optional[List[Tuple[str, str, str]]] = None,
        max_workers: int = 5,
    ):
        self.client = client
        self.editors = editors or EDITOR_ROLES
        self.max_workers = max(1, min(max_workers, 8))

    def _run_editor(
        self,
        role: str,
        aspect: str,
        focus: str,
        text: str,
        context_section: str,
    ) -> EditorReview:
        """单个编辑从一个角度审阅文本。"""
        messages = [
            {
                "role": "system",
                "content": EDITOR_SYSTEM_TEMPLATE.format(role=role, aspect=aspect, focus=focus),
            },
            {
                "role": "user",
                "content": (
                    f"{context_section}"
                    f"待审文本：\n{text}\n\n"
                    f"请从「{aspect}」角度输出审阅意见。"
                ),
            },
        ]
        review = self.client.structured_output(messages, EditorReview, temperature=0.4)
        review.editor_role = review.editor_role or role
        review.aspect = review.aspect or aspect
        return review

    def _aggregate(
        self,
        text: str,
        reviews: List[EditorReview],
        context_section: str,
    ) -> CouncilReport:
        """主编聚合各编辑意见，输出综合评价报告。"""
        reviews_text = ""
        for r in reviews:
            issues_text = "\n".join(
                f"    - [{i.aspect}] {i.description}（建议：{i.suggestion}）"
                for i in r.issues
            ) or "    - （未提出问题）"
            strengths_text = "\n".join(f"    - {s}" for s in r.strengths) or "    - （未列出）"
            reviews_text += (
                f"\n### {r.editor_role}（{r.aspect}，评分 {r.score}/10）\n"
                f"总体评价：{r.overall_assessment}\n"
                f"优点：\n{strengths_text}\n"
                f"问题：\n{issues_text}\n"
            )

        messages = [
            {"role": "system", "content": AGGREGATOR_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"{context_section}"
                    f"待审文本：\n{text}\n\n"
                    f"各编辑审阅意见：\n{reviews_text}\n"
                    f"请输出综合评价报告与改写指导。"
                ),
            },
        ]
        report = self.client.structured_output(messages, CouncilReport, temperature=0.4)
        report.editor_reviews = reviews
        return report

    def run(
        self,
        text: str,
        understanding: str = "",
        reference: str = "",
        style: str = "",
    ) -> CouncilReport:
        """运行集群审议：编辑并行审阅 → 主编聚合。

        Args:
            text: 待审阅的文本。
            understanding: 用户确认过的文本理解（纠偏后）。
            reference: 同人模式参考作品上下文。
            style: 二重身写作风格上下文。
        """
        context_section = build_injection(reference=reference, style=style, understanding=understanding)

        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = [
                pool.submit(self._run_editor, role, aspect, focus, text, context_section)
                for role, aspect, focus in self.editors
            ]
            reviews = [f.result() for f in futures]

        return self._aggregate(text, reviews, context_section)
