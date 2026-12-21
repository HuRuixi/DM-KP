"""世界wiki Agent：LLM 专职维护维基（ingest / refine / update / lint）。

- generate() —— 从文档摄入（ingest）：短文档单调用；长文档走「规划 → 分发 → 聚合」
               多智能体路径，每页独占输出预算，突破单次调用 maxtoken 限制
- refine()   —— 按自然语言指令维护维基：只送目录+相关页，LLM 返回变更页集，
               确定性应用（修复旧版整本 JSON 进 prompt 的 token 热点）
- update_from_text() —— 按文档新增文本增量维护
- lint()     —— 健康检查：孤立页、被引用但缺页、交叉链接缺失、潜在矛盾
"""

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from .llm_client import DeepSeekClient
from .world_wiki import WIKI_CATEGORIES, WikiPage, WorldWiki


# ------------------------------------------------------------------ #
#  结构化输出模型
# ------------------------------------------------------------------ #

class _WikiDraft(BaseModel):
    """单调用摄入的输出：世界名称 + 初始页面集。"""

    world_title: str = Field(default="未命名世界")
    pages: List[WikiPage] = Field(default_factory=list)


class PageSpec(BaseModel):
    """规划阶段：单个待建页面的规格。"""

    title: str = Field(..., description="页面标题")
    category: str = Field(default="概念", description="页面类别")
    brief: str = Field(default="", description="本页必须覆盖的要点清单")


class _WikiPlan(BaseModel):
    """规划阶段输出：世界名称 + 待建页面清单。"""

    world_title: str = Field(default="未命名世界")
    items: List[PageSpec] = Field(default_factory=list)


class _LinkPatch(BaseModel):
    """聚合阶段：单页交叉链接补丁。"""

    page_title: str = Field(default="")
    add_links: List[str] = Field(default_factory=list)


class _WikiEditorReview(BaseModel):
    """聚合阶段主编输出：概况主页 + 链接补丁 + 备注。"""

    overview_page: Optional[WikiPage] = None
    link_patches: List[_LinkPatch] = Field(default_factory=list)
    notes: str = Field(default="")


class WikiUpdate(BaseModel):
    """refine() 的输出：本轮维护的变更页集与日志。"""

    updated_pages: List[WikiPage] = Field(default_factory=list, description="需要新建或覆盖更新的页面")
    deleted_pages: List[str] = Field(default_factory=list, description="需要彻底删除的页面标题（谨慎使用）")
    log_entry: str = Field(default="", description="一句话维护日志")


class LintIssue(BaseModel):
    """lint() 发现的单个健康问题。"""

    page_title: str = Field(default="", description="相关页面标题（全局问题留空）")
    issue: str = Field(default="", description="问题描述")
    suggestion: str = Field(default="", description="修复建议")


class _LintTriage(BaseModel):
    """lint 初筛输出：全局疑似问题 + 需要深查的页面名单。"""

    global_issues: List[LintIssue] = Field(default_factory=list, description="仅凭摘要即可确认的问题（如缺页、信息框矛盾）")
    suspect_pages: List[str] = Field(default_factory=list, description="需要全文深查的页面标题（必须来自目录）")
    note: str = Field(default="", description="一句话初筛结论")


class LintReport(BaseModel):
    """lint() 的健康检查报告。"""

    issues: List[LintIssue] = Field(default_factory=list)
    summary: str = Field(default="", description="总体健康状况一句话评价")


def lint_structural_issues(wiki: WorldWiki) -> List[LintIssue]:
    """确定性结构检查（无 LLM，零 token）：坏链接 + 孤立页 + 同名重复页。

    - 坏链接：links 指向不存在的页面标题。
    - 孤立页：有效出链与入链均为零的页面（坏链接不计入有效链接）；
      概况主页豁免（它是入口而非孤立内容）。
    - 同名重复页：相同标题出现多次（目录合并/迁移残留），内容可能分裂。
    """
    titles = {p.title for p in wiki.pages if p.title.strip()}
    inbound: Dict[str, int] = {t: 0 for t in titles}
    outbound_valid: Dict[str, int] = {t: 0 for t in titles}
    issues: List[LintIssue] = []

    title_counts: Dict[str, int] = {}
    for page in wiki.pages:
        if page.title.strip():
            title_counts[page.title] = title_counts.get(page.title, 0) + 1
    for title, count in title_counts.items():
        if count > 1:
            issues.append(LintIssue(
                page_title=title,
                issue=f"同名重复页：标题「{title}」出现 {count} 次，内容可能分裂",
                suggestion="合并重复页面，保留信息更完整的一页",
            ))

    for page in wiki.pages:
        broken = [l for l in page.links if l not in titles]
        for link in page.links:
            if link in titles and link != page.title:
                inbound[link] += 1
                outbound_valid[page.title] += 1
        if broken:
            issues.append(LintIssue(
                page_title=page.title,
                issue=f"交叉引用缺失：links 指向不存在的页面 {broken}",
                suggestion="修正链接标题，或创建对应页面",
            ))

    overview = wiki.overview_page()
    for page in wiki.pages:
        if overview is not None and page.title == overview.title:
            continue
        if outbound_valid.get(page.title, 0) == 0 and inbound.get(page.title, 0) == 0:
            issues.append(LintIssue(
                page_title=page.title,
                issue="孤立页：没有任何有效出链，也没有其他页面链接到它",
                suggestion="补充与其他页面的交叉引用，或删除/合并该页",
            ))
    return issues


# ------------------------------------------------------------------ #
#  系统提示词
# ------------------------------------------------------------------ #

_GENERATE_SYSTEM_PROMPT = """你是一位维基百科式的世界设定编辑。请通读小说文档，为它建立一套「世界wiki」页面集。

页面类别（只能从其中选择）：概况 / 角色 / 地点 / 规则 / 科技 / 组织 / 事件 / 概念。
要求：
1. 必须有一页「概况」类别的主页：世界名称作标题，正文写当前概况（时代背景、世界格局、故事进展到哪），可含「剧情梗概」章节。
2. 每个重要角色一页：信息框填 species/status/abilities/goals/aliases/affiliations，正文写角色设定与当前状态（处境、关系、近况）。status 取值约定：存活 / 失踪 / 死亡 / 未知。同一角色的不同称呼（绰号、译名、简称）合并为一页，标题用文档中最常用的称谓，其余称呼填入 aliases。
3. 世界观中的硬性规则每规则一页：信息框填 description（具体可校验，如"普通人类无法直接操控雾气"）、scope、exceptions；正文可展开背景解释。
4. 重要地点、科技、组织、关键事件、核心概念各按其类别建页；信息框按需填关键属性，正文充分陈述。
5. 格式统一（硬约束）：所有页面首段为无标题导语（1-2 句总述）；小节一律使用 ### 三级标题，
   不得使用 #、##、#### 等其他级别，也不得只用加粗充当标题。
6. 基于文本客观提取，不编造；信息不足宁可不建页，也不虚构细节。
6. 每页正文要有实质内容（分节陈述设定与进展），不得只有一两句话的占位页。
7. 页面标题专名化且互不重复，同一实体不重复建页；正文以故事当前进展时点（文档末尾）为基准。
8. links 字段只填本页提及的、且确实包含在本次输出页面集中的其他页面标题，不得杜撰不存在的页面。"""

_PLAN_SYSTEM_PROMPT = """你是一位维基百科式世界设定的总规划师。请通读小说文档，为它的「世界wiki」制定建页规划。

页面类别（只能从其中选择）：概况 / 角色 / 地点 / 规则 / 科技 / 组织 / 事件 / 概念。
要求：
1. 穷尽文档中所有具名实体与设定条目：所有出场角色（含只出现一次的配角）、所有地点、
   每一条世界硬规则（每条单独一页）、所有科技/组织/关键事件/核心概念，外加一页「概况」主页。
2. 宁多勿漏：只被提及一次的设定也要建页；通常 10-25 页。
3. 去重合并：同一实体的不同称呼（绰号、译名、简称、身份代称）只规划一页，
   标题用文档中最常用的称谓，其余称呼写进该页 brief（供撰稿人填入 aliases）。
4. 每页给出 3-6 条具体 brief：本页必须覆盖的要点清单（供撰稿人写作），
   要点须来自文档实际内容，避免「介绍该角色」式空话。
5. category 字段必须准确归类，不得都堆在「概念」。
6. 基于文本客观规划，不编造文档中不存在的事物。"""

_WRITE_SYSTEM_PROMPT = """你是一位维基百科撰稿人，负责为「世界wiki」撰写一个条目页面。

全 wiki 页面清单（供交叉引用）：{all_titles}

要求：
1. 标题原样输出：title 字段必须一字不差地使用任务指定的页面标题，不得改名、翻译或加前后缀。
2. 正文 600-1000 字，分节陈述，内容必须来自文档，细节充分，不得一笔带过；
   正文以故事当前进展时点（文档末尾）为基准。
3. 格式统一（硬约束）：首段为无标题导语（1-2 句总述）；小节一律使用 ### 三级标题，
   不得使用 #、##、#### 等其他级别，也不得只用加粗充当标题；分节参考该类别结构
   （角色：背景与经历/能力与规则/人际关系/当前状况；规则：规则内容/适用与例外/背景缘由；
   地点：地理与环境/特点/当前状况；其余类别：概述/细节/影响）。
4. 真实性优先于字数：文档中关于本页的信息不足时如实从简（可短于 600 字），
   严禁虚构情节、关系或设定来凑满字数。
4. 信息框填全该类别关键字段：角色页填 species/status/abilities/goals/aliases/affiliations
   （status 取值：存活 / 失踪 / 死亡 / 未知）；规则页填 description（具体可校验）/scope/exceptions；
   地点页填 properties；其余类别按需填关键属性。
5. links 只能从上述页面清单中选取本页正文提及的页面标题；清单之外的标题一律不得使用，不确定就不加。
6. 维基式转述，不得大段照抄原文。
7. 只输出本页，不要输出其他页面。"""

_EDITOR_SYSTEM_PROMPT = """你是「世界wiki」的主编。撰稿人们已按规划完成各条目，你将看到目录与各页摘要，请做最后的聚合审订：

1. 撰写或重写「概况」主页（overview_page）：综合全部条目，写当前世界概况（时代背景、世界格局、
   故事进展到哪、各方状态），600-1000 字；首段为无标题导语，小节一律使用 ### 三级标题；
   如条目摘要间存在矛盾，在概况中标注。
2. 检查交叉引用：仅当某页摘要中明确出现另一页标题而其 links 可能缺失时，才给出链接补丁
   （link_patches）——你只能看到摘要，不确定的链接不要打，宁缺勿滥。
3. notes 写一句话总评（如「规划 20 页，聚合完成」）。"""

_REFINE_SYSTEM_PROMPT = """你是一位维基百科式的世界设定维护者。用户会给你一条维护指令，你据此输出需要变更的页面集合。

当前世界wiki目录：
{index}

用户维护指令：
{instruction}

要求：
1. 只输出需要新建或更新的页面（updated_pages），未涉及的页面不要输出。
2. 更新已有页面时保持其 page_id 与类别不变，输出该页的完整新内容（信息框+正文+链接）。
3. 新信息出现时：更新相关已有页面，必要时新建页面；发现矛盾时在相关页面正文中标注冲突。
4. 维护交叉引用：新建/更新页面提及的其他页面标题写入 links。
5. 若某页面彻底无用、重复或错误，可将其标题列入 deleted_pages 彻底删除（谨慎使用）。
6. log_entry 用一句话概括本轮维护（如「refine | 更新林朔角色页，新建雾核科技页」）。"""

_INTERVENE_PLAN_PROMPT = """你是一位维基百科式世界设定的总规划师。用户提供了一份长篇设定文件，作为不可违背的「天意」注入现有世界wiki。请对比设定文件与现有 wiki 目录，制定变更规划。

页面类别：概况 / 角色 / 地点 / 规则 / 科技 / 组织 / 事件 / 概念。
要求：
1. 穷尽设定文件中的所有具名实体与设定条目：角色、地点、每条硬规则（单独一页）、科技/组织/事件/概念。
2. 对每个条目给出 brief：注明「新建」或「修订」，并列出设定文件要求本页覆盖的要点；若与现有卡片冲突，在 brief 中点名冲突处（以设定文件为准）。
3. 设定文件未涉及的既有页面不要列入规划（它们将原样保留）。
4. 如果现有 wiki 为空，则全部按新建规划。"""

_INTERVENE_WRITE_PROMPT = """你是一位维基百科撰稿人。用户提供的长篇设定文件是不可违背的「天意」，
你负责为世界wiki撰写/修订一个条目页面。

全 wiki 页面清单（供交叉引用）：{all_titles}

要求：
1. 天意优先：本页现有内容与设定文件冲突时，以设定文件为准改写；设定文件未提及的既有信息予以保留合并。
2. 正文 600-1000 字，细节必须来自设定文件或本页现有内容，不得编造。
3. 格式统一（硬约束）：首段为无标题导语；小节一律使用 ### 三级标题，
   不得使用 #、##、#### 等其他级别，也不得只用加粗充当标题。
4. 信息框填全该类别关键字段：角色页填 species/status/abilities/goals/aliases/affiliations；
   规则页填 description（具体可校验）/scope/exceptions；地点页填 properties；其余类别按需填关键属性。
5. links 从上述页面清单中选取本页正文提及的页面标题。
6. 只输出本页，不要输出其他页面。"""

_LINT_SYSTEM_PROMPT = """你是一位维基健康检查员。请检查以下世界wiki，找出健康问题：
1. 孤立页：没有任何其他页面链接到它、它也不链接任何页面的页面。
2. 缺页：正文中明显提及的重要事物（角色/地点/概念）没有自己的页面。
3. 交叉引用缺失：页面 links 指向不存在的页面标题。
4. 潜在矛盾：不同页面的信息框或正文陈述互相冲突。
只报告真实存在的问题，给出修复建议，不要凑数。"""

_LINT_TRIAGE_PROMPT = """你是维基健康检查员的第一道筛查。你将看到世界wiki的目录与各页信息框摘要（无正文全文），请：

1. 仅凭摘要即可确认的问题，直接列入 global_issues：
   - 缺页：多个页面摘要都提及的重要事物（角色/地点/概念）没有自己的页面；
   - 信息框矛盾：不同页面信息框对同一事实的陈述互相冲突（如某角色一页标"存活"另一页称"已死亡"）。
2. 仅凭摘要无法判断、但值得细查的页面，把标题列入 suspect_pages（必须一字不差来自目录），例如：
   - 摘要暗示与其他页面可能矛盾、需要核对正文的页面；
   - 摘要过空或信息框过简、疑似占位页的角色或规则页面。
3. 不确定就不要报，初筛宁缺勿滥；suspect_pages 不超过 8 页。
4. note 写一句话初筛结论。

目录与信息框摘要：
{digest}"""

_LINT_DEEP_PROMPT = """你是维基健康检查员。以下是初筛标记的疑似页面全文，请逐页核对正文，只报告真实存在的问题：
1. 潜在矛盾：这些页面之间（或与摘要结论）正文陈述互相冲突。
2. 内容问题：占位页（正文过简无实质信息）、正文与信息框矛盾。
只报告确认存在的问题并给出修复建议，不要凑数；没有问题就返回空 issues。"""


class WorldWikiAgent:
    """世界wiki Agent：摄入生成、对话维护、健康检查。"""

    SINGLE_CALL_DOC_THRESHOLD = 1500  # 短文档回退单调用阈值
    WRITER_MAX_WORKERS = 5            # 分发撰写并行度
    DOC_WINDOW = 20000                # 分发撰写时的文档输入窗口
    LINT_SINGLE_CALL_MAX_PAGES = 12   # ≤此页数回退单轮整本 lint（沿用 _related_pages 惯例）
    LINT_DEEP_MAX_PAGES = 8           # lint 深查页数上限

    def __init__(self, client: DeepSeekClient):
        self.client = client

    # ------------------------------------------------------------------ #
    #  摄入：从文档生成初始维基
    # ------------------------------------------------------------------ #
    def generate(
        self,
        document_text: str,
        understanding: str = "",
        progress: Optional[Callable[[str], None]] = None,
    ) -> WorldWiki:
        """从文档摄入（ingest），生成初始世界wiki。

        短文档走单调用；长文档走「规划 → 分发 → 聚合」多智能体路径，
        每页独占输出预算，突破单次调用的 maxtoken 限制。

        Args:
            document_text: 文档全文。
            understanding: 已确认的文本理解（可选，提供时作为辅助上下文）。
            progress: 可选进度回调（GUI 展示用），在各阶段转换时调用。
        """
        if len(document_text) < self.SINGLE_CALL_DOC_THRESHOLD:
            if progress:
                progress("📖 短文档，单调用生成...")
            return self._generate_single(document_text, understanding=understanding)
        return self._generate_multi_agent(document_text, understanding=understanding, progress=progress)

    @staticmethod
    def _wrap_understanding(document_text: str, understanding: str) -> str:
        user_content = f"文档内容：\n{document_text}"
        if understanding:
            user_content = f"【已确认的文本理解】\n{understanding}\n\n{user_content}"
        return user_content

    def _generate_single(self, document_text: str, understanding: str = "") -> WorldWiki:
        """单调用摄入（短文档路径）。"""
        messages = [
            {"role": "system", "content": _GENERATE_SYSTEM_PROMPT},
            {"role": "user", "content": self._wrap_understanding(document_text, understanding)},
        ]
        draft = self.client.structured_output(messages, _WikiDraft, temperature=0.4)

        wiki = WorldWiki(title=draft.world_title or "未命名世界")
        for page in draft.pages:
            if page.category not in WIKI_CATEGORIES:
                page.category = "概念"
            wiki.upsert_page(page)
        if wiki.overview_page() is None:
            self._ensure_overview(wiki, document_text)
        wiki.mark_setting_source(document_text)  # generate 的输入分流后为设定文本
        wiki.log_entry(f"ingest | 从设定文本生成初始维基，共 {len(wiki.pages)} 页")
        return wiki

    def _generate_multi_agent(
        self,
        document_text: str,
        understanding: str = "",
        progress: Optional[Callable[[str], None]] = None,
    ) -> WorldWiki:
        """多智能体摄入：规划 → 并行撰写 → 主编聚合。"""
        report = progress or (lambda _t: None)

        # 阶段1：规划建页清单
        report("📋 正在规划建页清单...")
        plan = self._plan(document_text, understanding)
        items = [it for it in plan.items if it.title.strip()]
        if not items:
            # 规划失败兜底：回退单调用
            return self._generate_single(document_text, understanding=understanding)

        wiki = WorldWiki(title=plan.world_title or "未命名世界")
        doc_window = document_text[-self.DOC_WINDOW:]
        all_titles = "、".join(it.title for it in items)
        report(f"📋 规划完成：{len(items)} 页，并行撰写中...")

        # 阶段2：并行撰写各页（单页失败跳过，不中断）
        pages: List[WikiPage] = []
        failed = 0
        done = 0
        with ThreadPoolExecutor(max_workers=min(self.WRITER_MAX_WORKERS, 8)) as pool:
            futures = [
                pool.submit(self._write_page, spec, doc_window, all_titles, understanding)
                for spec in items
            ]
            for fut in as_completed(futures):
                page = fut.result()
                done += 1
                if page is not None:
                    pages.append(page)
                    report(f"✍️ 完成「{page.title}」（{done}/{len(items)}）")
                else:
                    failed += 1
                    report(f"⚠️ 一页撰写失败，已跳过（{done}/{len(items)}）")

        for page in pages:
            if page.category not in WIKI_CATEGORIES:
                page.category = "概念"
            wiki.upsert_page(page)

        # 阶段3：主编聚合（概况页综合 + 链接补丁）
        report("🧷 主编聚合中：概况综合 + 交叉引用审订...")
        self._aggregate(wiki)
        self._ensure_overview(wiki, document_text)

        wiki.mark_setting_source(document_text)  # generate 的输入分流后为设定文本
        wiki.log_entry(
            f"ingest | 多智能体摄入：规划{len(items)}页·成功{len(pages)}页"
            + (f"·失败{failed}页" if failed else "")
        )
        return wiki

    def _plan(self, document_text: str, understanding: str) -> _WikiPlan:
        """阶段1：规划建页清单。"""
        messages = [
            {"role": "system", "content": _PLAN_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": self._wrap_understanding(document_text, understanding) + "\n\n请输出建页规划。",
            },
        ]
        return self.client.structured_output(messages, _WikiPlan, temperature=0.4)

    def _write_page(
        self,
        spec: PageSpec,
        doc_window: str,
        all_titles: str,
        understanding: str = "",
    ) -> Optional[WikiPage]:
        """阶段2：撰写单个页面；失败返回 None（调用方容错跳过）。"""
        brief_line = f"\n本页必须覆盖的要点：{spec.brief}" if spec.brief else ""
        user_content = (
            self._wrap_understanding(doc_window, understanding)
            + f"\n\n请撰写页面「{spec.title}」（类别：{spec.category}）。{brief_line}"
        )
        messages = [
            {"role": "system", "content": _WRITE_SYSTEM_PROMPT.format(all_titles=all_titles)},
            {"role": "user", "content": user_content},
        ]
        try:
            page = self.client.structured_output(messages, WikiPage, temperature=0.6)
        except Exception:
            return None
        if not page.title.strip():
            page.title = spec.title
        return page

    def _aggregate(self, wiki: WorldWiki) -> None:
        """阶段3：主编聚合——概况页综合 + 链接补丁确定性应用（失败静默跳过）。"""
        messages = [
            {"role": "system", "content": _EDITOR_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"当前 wiki 目录与各页摘要：\n{wiki.index_markdown()}\n\n请输出聚合审订结果。",
            },
        ]
        try:
            review = self.client.structured_output(messages, _WikiEditorReview, temperature=0.4)
        except Exception:
            return

        if review.overview_page and review.overview_page.content.strip():
            overview = review.overview_page
            overview.category = "概况"
            if not overview.title.strip():
                overview.title = wiki.title
            wiki.upsert_page(overview)

        titles = {p.title for p in wiki.pages}
        for patch in review.link_patches:
            page = wiki.find_by_title(patch.page_title)
            if page is None:
                continue
            page.links = sorted(
                set(page.links) | {l for l in patch.add_links if l in titles and l != page.title}
            )

    # ------------------------------------------------------------------ #
    #  维护：按自然语言指令更新
    # ------------------------------------------------------------------ #
    @staticmethod
    def _resolve_page_id(wiki: WorldWiki, title: str) -> Optional[str]:
        """标题近似归并：与现有页标题互含且唯一时返回其 page_id，防止重复建页。"""
        exact = wiki.find_by_title(title)
        if exact is not None:
            return exact.normalized_id()
        if len(title.strip()) < 2:
            return None
        hits = [
            p for p in wiki.pages
            if p.title and (title in p.title or p.title in title)
        ]
        if len(hits) == 1:
            return hits[0].normalized_id()
        return None

    def refine(self, wiki: WorldWiki, user_instruction: str) -> Tuple[WorldWiki, List[str]]:
        """按用户指令维护维基，返回 (更新后的 wiki, 本轮变更的页面标题列表)。"""
        wiki, changed, _deleted = self._maintain(wiki, user_instruction, source="refine")
        return wiki, changed

    def update_from_text(
        self,
        wiki: WorldWiki,
        new_text: str,
        note: str = "",
    ) -> Tuple[WorldWiki, List[str], List[str]]:
        """按文档新增文本增量维护维基（ingest 增量）。

        概况主页必定参与（故事进展总会刷新它），其余按标题匹配相关页。

        Args:
            wiki: 当前世界wiki。
            new_text: 检测到的新增文本。
            note: 附加提示（如「文档中部有改动，文本取自末尾窗口」）。

        Returns:
            (更新后的 wiki, 更新页面标题, 删除页面标题)。
        """
        instruction = (
            "故事新增内容如下，请据此维护世界wiki："
            "更新受影响页面（特别是概况页的故事进展与相关角色的当前状态），"
            "为新增的角色/地点/规则/科技/组织/事件等建立新页面，维护交叉引用与 links。"
            f"{('（' + note + '）') if note else ''}\n\n新增内容：\n{new_text}"
        )
        return self._maintain(wiki, instruction, source="update", extra_pages=self._overview_as_list(wiki))

    @staticmethod
    def _overview_as_list(wiki: WorldWiki) -> List[WikiPage]:
        """概况页包装为列表（无则空列表），用于维护时强制携带。"""
        overview = wiki.overview_page()
        return [overview] if overview else []

    def _maintain(
        self,
        wiki: WorldWiki,
        instruction: str,
        source: str,
        extra_pages: Optional[List[WikiPage]] = None,
    ) -> Tuple[WorldWiki, List[str], List[str]]:
        """维护主流程：只送目录+相关页全文，LLM 返回变更页集，确定性应用。

        Args:
            extra_pages: 强制携带全文的页面（如概况页），与相关页去重合并。

        Returns:
            (更新后的 wiki, 更新页面标题, 删除页面标题)。
        """
        index = wiki.index_markdown()
        related = self._related_pages(wiki, instruction)
        seen = {p.normalized_id() for p in related}
        related += [p for p in (extra_pages or []) if p.normalized_id() not in seen]
        if related:
            pages_text = "\n\n".join(WorldWiki._page_to_md(p) for p in related)
            index += f"\n\n相关页面全文：\n{pages_text}"

        messages = [
            {
                "role": "system",
                "content": _REFINE_SYSTEM_PROMPT.format(index=index, instruction=instruction),
            },
            {"role": "user", "content": "请输出本轮需要变更的页面集合。"},
        ]
        try:
            update = self.client.structured_output(messages, WikiUpdate, temperature=0.4)
        except Exception:
            return wiki, [], []

        # 先删后增：删除彻底无用的页面，再应用新建/更新
        deleted: List[str] = []
        for title in update.deleted_pages:
            page = wiki.find_by_title(title.strip())
            if page is not None:
                wiki.remove_page(page.normalized_id())
                deleted.append(page.title)

        changed: List[str] = []
        for page in update.updated_pages:
            if not page.title.strip():
                continue
            if page.category not in WIKI_CATEGORIES:
                page.category = "概念"
            merged_id = self._resolve_page_id(wiki, page.title)
            if merged_id:
                page.page_id = merged_id
            wiki.upsert_page(page)
            changed.append(page.title)
        if changed or deleted:
            wiki.log_entry(
                update.log_entry
                or f"{source} | {instruction[:30]} → 更新 {len(changed)} 页"
                + (f"，删除 {len(deleted)} 页" if deleted else "")
            )
        return wiki, changed, deleted

    def _related_pages(self, wiki: WorldWiki, instruction: str, limit: int = 8) -> List[WikiPage]:
        """控制 prompt 体积：小维基全送；大维基只送指令中提及的相关页面。"""
        if len(wiki.pages) <= 12:
            return list(wiki.pages)
        hits = [p for p in wiki.pages if p.title and p.title in instruction]
        return hits[:limit]

    @staticmethod
    def _ensure_overview(wiki: WorldWiki, document_text: str) -> None:
        """兜底：缺失概况主页时创建。"""
        if wiki.overview_page() is None:
            wiki.upsert_page(WikiPage(
                title=wiki.title,
                category="概况",
                content=document_text[:500],
            ))

    # ------------------------------------------------------------------ #
    #  天意干预：长篇设定文件 → 增量重构 wiki
    # ------------------------------------------------------------------ #
    def intervene(
        self,
        wiki: Optional[WorldWiki],
        setting_text: str,
        progress: Optional[Callable[[str], None]] = None,
    ) -> Tuple[WorldWiki, List[str]]:
        """天意干预：以长篇设定文件为天意（canon），增量重构世界wiki。

        与现有卡片冲突时以设定文件为准；未涉及的卡片原样保留。
        短文本回退单调用维护；长文本走「规划 → 分发 → 聚合」多智能体路径。
        不触碰文档来源锚点（锚点绑定故事文档，而非设定文件）。

        Args:
            wiki: 当前世界wiki（None 时从 0 创建）。
            setting_text: 设定文件全文。
            progress: 可选进度回调。

        Returns:
            (更新后的 wiki, 变更页面标题列表)。
        """
        report = progress or (lambda _t: None)
        if wiki is None:
            wiki = WorldWiki()

        # 短文本回退：单调用维护
        if len(setting_text) < self.SINGLE_CALL_DOC_THRESHOLD:
            instruction = (
                "以下设定宣告为不可违背的天意：与现有卡片冲突时以宣告为准改写；"
                "据此更新相关卡片，必要时新建卡片；同步刷新概况页与交叉引用。\n\n"
                f"设定宣告：\n{setting_text}"
            )
            wiki, changed, _deleted = self._maintain(
                wiki, instruction, source="天意干预",
                extra_pages=self._overview_as_list(wiki),
            )
            wiki.mark_setting_source(setting_text)
            return wiki, changed

        # 阶段1：规划变更清单
        report("📋 正在解析设定文件，规划变更清单...")
        index = wiki.index_markdown() if wiki.pages else "（当前 wiki 为空，全部新建）"
        messages = [
            {"role": "system", "content": _INTERVENE_PLAN_PROMPT},
            {
                "role": "user",
                "content": f"现有 wiki 目录：\n{index}\n\n设定文件全文：\n{setting_text}\n\n请输出变更规划。",
            },
        ]
        plan = self.client.structured_output(messages, _WikiPlan, temperature=0.4)
        items = [it for it in plan.items if it.title.strip()]
        if not items:
            return wiki, []
        if plan.world_title and wiki.title == "未命名世界":
            wiki.title = plan.world_title

        doc_window = setting_text[-self.DOC_WINDOW:]
        all_titles = "、".join(it.title for it in items)
        report(f"📋 规划完成：{len(items)} 页变更，并行撰写中...")

        # 阶段2：并行撰写各变更页（单页失败跳过，不中断）
        pages: List[WikiPage] = []
        failed = 0
        done = 0
        with ThreadPoolExecutor(max_workers=min(self.WRITER_MAX_WORKERS, 8)) as pool:
            futures = [
                pool.submit(self._write_intervention_page, spec, doc_window, all_titles, wiki)
                for spec in items
            ]
            for fut in as_completed(futures):
                page = fut.result()
                done += 1
                if page is not None:
                    pages.append(page)
                    report(f"✍️ 完成「{page.title}」（{done}/{len(items)}）")
                else:
                    failed += 1
                    report(f"⚠️ 一页撰写失败，已跳过（{done}/{len(items)}）")

        changed: List[str] = []
        for page in pages:
            if page.category not in WIKI_CATEGORIES:
                page.category = "概念"
            merged_id = self._resolve_page_id(wiki, page.title)
            if merged_id:
                page.page_id = merged_id
            wiki.upsert_page(page)
            changed.append(page.title)

        # 阶段3：主编聚合（概况综合 + 链接补丁，复用摄入聚合）
        report("🧷 主编聚合中：概况综合 + 交叉引用审订...")
        self._aggregate(wiki)
        self._ensure_overview(wiki, setting_text)

        wiki.mark_setting_source(setting_text)  # 天意干预执行的是设定文本
        wiki.log_entry(
            f"天意干预 | 规划{len(items)}页·变更{len(changed)}页"
            + (f"·失败{failed}页" if failed else "")
        )
        return wiki, changed

    def _write_intervention_page(
        self,
        spec: PageSpec,
        doc_window: str,
        all_titles: str,
        wiki: WorldWiki,
    ) -> Optional[WikiPage]:
        """天意干预阶段2：撰写/修订单个页面（天意优先、既有信息合并）；失败返回 None。"""
        existing = wiki.find_by_title(spec.title)
        existing_md = WorldWiki._page_to_md(existing) if existing else "（新页面）"
        brief_line = f"\n本页必须覆盖的要点：{spec.brief}" if spec.brief else ""
        user_content = (
            f"设定文件全文：\n{doc_window}\n\n"
            f"该页现有内容：\n{existing_md}\n\n"
            f"请撰写页面「{spec.title}」（类别：{spec.category}）。{brief_line}"
        )
        messages = [
            {"role": "system", "content": _INTERVENE_WRITE_PROMPT.format(all_titles=all_titles)},
            {"role": "user", "content": user_content},
        ]
        try:
            page = self.client.structured_output(messages, WikiPage, temperature=0.6)
        except Exception:
            return None
        if not page.title.strip():
            page.title = spec.title
        return page

    # ------------------------------------------------------------------ #
    #  体检问题定向修复
    # ------------------------------------------------------------------ #
    def fix_lint_issue(
        self,
        wiki: WorldWiki,
        issue: "LintIssue",
    ) -> Tuple[WorldWiki, List[str], List[str]]:
        """按单条体检问题指挥维护：更新/新建/删除直接相关页面。

        Returns:
            (更新后的 wiki, 更新页面标题, 删除页面标题)。
        """
        return self.fix_lint_issues(wiki, [issue])

    def fix_lint_issues(
        self,
        wiki: WorldWiki,
        issues: List["LintIssue"],
    ) -> Tuple[WorldWiki, List[str], List[str]]:
        """批量修复体检问题：全部排队问题合并为一条维护指令，单次 LLM 调用完成，节省 token。

        Returns:
            (更新后的 wiki, 更新页面标题, 删除页面标题)。
        """
        if not issues:
            return wiki, [], []
        issue_lines = "\n".join(
            f"[{i}] 页面：{it.page_title or '（全局问题）'}｜问题：{it.issue}｜建议：{it.suggestion}"
            for i, it in enumerate(issues, 1)
        )
        instruction = (
            "请逐一修复以下世界wiki 健康问题（共 %d 条）：\n%s\n"
            "要求：只新建/更新/删除与修复这些问题直接相关的页面；"
            "若修复需要删除页面（如重复页、错误页），将其标题列入 deleted_pages。"
        ) % (len(issues), issue_lines)
        return self._maintain(wiki, instruction, source="lint-fix")

    # ------------------------------------------------------------------ #
    #  健康检查
    # ------------------------------------------------------------------ #
    def lint(self, wiki: WorldWiki) -> LintReport:
        """健康检查：确定性结构检查 + 摘要初筛 + 疑似页深查。

        ≤LINT_SINGLE_CALL_MAX_PAGES 页的小 wiki 回退单轮整本 lint（行为不变）；
        大 wiki 三段式，避免整本进 prompt 的 token 热点。
        """
        if len(wiki.pages) <= self.LINT_SINGLE_CALL_MAX_PAGES:
            return self.lint_full(wiki)

        structural = lint_structural_issues(wiki)

        # 初筛：目录 + 各页信息框压缩摘要（无正文）
        digest_parts = [wiki.index_markdown(), "", "各页信息框与正文摘录："]
        for p in wiki.pages:
            info = json.dumps(p.infobox, ensure_ascii=False) if p.infobox else "{}"
            excerpt = p.content.strip().replace("\n", " ")[:100]
            digest_parts.append(f"- {p.title}（{p.category}）{info}｜正文摘录：{excerpt}")
        digest = "\n".join(digest_parts)
        triage = self.client.structured_output(
            [
                {"role": "system", "content": _LINT_TRIAGE_PROMPT.format(digest=digest)},
                {"role": "user", "content": "请输出初筛结果。"},
            ],
            _LintTriage,
            temperature=0.3,
        )

        # 疑似页名单确定性过滤：只保留真实存在的标题，防 LLM 幻觉页名
        real_titles = {p.title for p in wiki.pages}
        suspects = [t for t in triage.suspect_pages if t in real_titles][: self.LINT_DEEP_MAX_PAGES]

        deep_issues: List[LintIssue] = []
        summary = triage.note
        if suspects:
            pages_text = "\n\n".join(
                WorldWiki._page_to_md(p) for p in wiki.pages if p.title in suspects
            )
            deep = self.client.structured_output(
                [
                    {"role": "system", "content": _LINT_DEEP_PROMPT},
                    {"role": "user", "content": f"疑似页面全文：\n\n{pages_text}\n\n请输出深查报告。"},
                ],
                LintReport,
                temperature=0.3,
            )
            deep_issues = deep.issues
            summary = deep.summary or triage.note

        # 合并去重（按 页面+问题描述）
        seen = set()
        merged: List[LintIssue] = []
        for issue in [*structural, *triage.global_issues, *deep_issues]:
            key = (issue.page_title, issue.issue)
            if key not in seen:
                seen.add(key)
                merged.append(issue)
        return LintReport(issues=merged, summary=summary)

    def lint_full(self, wiki: WorldWiki) -> LintReport:
        """整本全文单次体检（原 lint 逻辑：深度体检模式 / 小 wiki 回退用）。"""
        messages = [
            {"role": "system", "content": _LINT_SYSTEM_PROMPT},
            {"role": "user", "content": f"世界wiki 全文：\n\n{wiki.to_markdown()}\n\n请输出健康检查报告。"},
        ]
        return self.client.structured_output(messages, LintReport, temperature=0.3)
