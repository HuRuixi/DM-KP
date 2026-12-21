# 问题3收尾 + 问题5（lint token 热点改造）实施计划

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** （问题3 收尾）对已提交的 C1/C2/C3 修复做 GUI 冒烟验证并同步受保护文档；（问题5）将 `WorldWikiAgent.lint()` 从「整本 wiki 进单次 prompt」改造为「确定性结构检查 + 摘要初筛 + 疑似页深查」三段式管道，大 wiki 预计省 60-70% token，小 wiki 行为完全不变。

**Architecture:** lint 改造分三层——(1) **确定性结构检查**（纯 Python，零 token、零召回损失）：坏链接、孤立页直接从页面数据计算；(2) **LLM 初筛**：只送目录索引 + 各页信息框压缩摘要，返回全局问题与疑似页名单；(3) **LLM 深查**：仅对疑似页送全文确认。≤12 页的小 wiki 回退现有单轮整本 lint（行为不变）；原逻辑保留为公开的 `lint_full()`，GUI 提供「深度体检」开关（默认关）。

**Tech Stack:** Python 3.10+ / Pydantic / Streamlit / 既有 `DeepSeekClient.structured_output` mock 测试模式。

---

## 背景与现状（2026-08-14 核实）

### 问题3 现状：代码修复已完成

| 项 | 状态 | 证据 |
|----|------|------|
| `history` 无上限 | ✅ 已修复（HISTORY_MAX=200 滚动封顶） | commit `0fe169c`，测试 `test_history_size_cap` |
| `replace_selection` 首次匹配误替换 | ✅ 已修复（多次匹配拒绝替换 + `count_selection()` + GUI 两处提示） | commit `06ca913`，测试 `test_replace_selection_ambiguous` |
| `probe_issue.py` 在根目录 | ✅ 已移至 `scripts/` | commit `4e6c341` |

**剩余：** ① GUI 冒烟未做（单测过了，但 app.py 两个替换按钮的实际交互未验证）；② `CLAUDE.md`/`AGENTS.md` 中关于这两处缺陷的「可精简点/已知风险」描述已过时（这两个文件是受保护文件，写入需用户批准）。

### 问题5 现状：lint() 整本进 prompt

- `src/writing_assistant/world_wiki_agent.py:624-630`：`lint()` 把 `wiki.to_markdown()`（全部页面全文）注入单次调用。25 页 wiki（每页 600-1000 字）≈ 2 万+ 字符/次。
- `lint()` 目前**没有直接测试**（仅有 `fix_lint_issue(s)` 的测试，tests/test_basic.py:1534-1597）。
- 可用的廉价摘要表示已存在：`index_markdown()`（world_wiki.py:291，目录+一行摘要）、`WikiPage.one_liner()`（:64）、`infobox` dict、`_page_to_md()`（:308，单页全文）。
- GUI 体检入口：app.py:1960-2037（`world_wiki_stage == "linting"`），报告缓存于 `wiki_lint_report`/`wiki_lint_version`（仅按 wiki version 失效，**不含检查模式维度**）。

### 执行环境要点（实现者必读）

- 运行仓库 Python 必须 `env -u PYTHONPATH .venv/Scripts/python.exe ...`（终端会话的 PYTHONPATH 指向 Hermes 自身 venv，会遮蔽仓库依赖）。
- 测试：`env -u PYTHONPATH PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe tests/test_basic.py`；新测试函数**必须手工登记到文件末尾 `__main__` 列表**（非 pytest 收集）。
- 测试基线：当前 64 个测试函数全绿。
- `CLAUDE.md`/`AGENTS.md` 是受保护文件——涉及它们的任务先向用户请求批准。

---

## Part 0：问题3 收尾

### Task V1: GUI 冒烟验证（无代码改动）

**Objective:** 在真实 Streamlit 运行中验证 C1/C2 修复的交互路径。

**Step 1:** 启动应用：
```bash
cd "C:/Users/Lawrence_h/Desktop/Personal Material/写作助理agent"
env -u PYTHONPATH .venv/Scripts/python.exe -m streamlit run app.py
```
**预期：** 正常启动无 traceback（同时验证 app.py 两处 patch 无运行时错误）。

**Step 2:** 冒烟「优化替换」路径（app.py:2400 调用点）：
1. 侧边栏加载示例文档（或粘贴含重复段落的文本：如两段相同的句子）。
2. 复制其中一段重复句子到「选中段落」框。
3. 无 API Key 时无法跑真实优化——改为直接验证提示分支：由于 `replace_selection` 现在对多次匹配返回 False，可在 Python 层先验证（已由单测覆盖），GUI 层只验证按钮渲染无异常、错误提示分支文案正确（多次匹配 → 「选中段落在文档中出现多次」warning；未找到 → error）。
4. 有 API Key 时走完整流程：优化 → 🔄 替换原文 → 验证重复选区出现 warning 而非误改文档。

**Step 3:** 冒烟「协作改写替换」路径（app.py:2499 调用点）：同上（需 API Key；无 Key 时静态验证分支代码即可）。

**Step 4:** history 上限冒烟：连续执行若干操作（加载示例、保存记忆等）>5 次，导出记忆 JSON，确认 `history` 字段正常追加、文件可读。

**验证记录：** 在 commit message 或 PR 描述中记录每项结果（通过/不适用原因）。

### Task V2: 同步受保护文档中的过时缺陷描述

**Objective:** 删除/更新 CLAUDE.md、AGENTS.md 中已被 C1/C2 修复的「可精简点/已知风险」。

**前置：** 先向用户请求批准写入这两个受保护文件。

**Files:**
- Modify: `CLAUDE.md` —— memory.py 一节「可精简点」中 `history` 无上限、`replace_selection` 易误匹配两条改为「已修复（2026-08-14）：HISTORY_MAX=200 滚动封顶；多次匹配拒绝替换 + count_selection()」；`replace_selection` 的 API 说明「仅首次匹配」改为「多次匹配时拒绝替换」。
- Modify: `AGENTS.md` —— 「安全注意事项」中 `replace_selection` 误匹配条目（行 ~127）改为已修复说明。

**验证:** `grep -n "首次匹配\|无大小限制" CLAUDE.md AGENTS.md` 只剩「已修复」语境。

---

## Part 1：问题5 — lint() token 热点改造

### Task L1: 确定性结构检查（TDD）

**Objective:** 坏链接与孤立页检查纯 Python 化——零 token、零召回损失，替代 LLM 做它并不擅长的机械检查。

**Files:**
- Test: `tests/test_basic.py`（新增 `test_lint_structural_checks`，登记到 `__main__` 列表）
- Modify: `src/writing_assistant/world_wiki_agent.py`（新增模块级函数）

**Step 1 写失败测试：**

```python
def test_lint_structural_checks():
    """确定性结构检查：坏链接与孤立页，无需 LLM。"""
    from writing_assistant.world_wiki_agent import lint_structural_issues
    wb = _build_test_wiki()  # 既有辅助函数：林朔页 links=["雾都"]，概况/上城区/禁穿天轨/雾核无 links
    # 注入一个坏链接与一个孤立页
    wb.upsert_page(WikiPage(title="雾兽", category="角色", content="独居雾中。", links=["不存在的页"]))
    issues = lint_structural_issues(wb)
    texts = [i.issue for i in issues]
    assert any("不存在的页" in t for t in texts), "应检出坏链接"
    assert any("雾兽" in t and "孤立" in t for t in texts), "雾兽（坏链接不算有效链接）应判为孤立页"
    # 正常页面不误报：林朔 links 到雾都，雾都作为概况页被林朔引用
    assert not any("林朔" in t and "孤立" in t for t in texts)
    print("✅ lint 确定性结构检查正常")
```

**Step 2 运行验证失败：**
`env -u PYTHONPATH PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe tests/test_basic.py`
预期：FAIL — `ImportError: cannot import name 'lint_structural_issues'`。

**Step 3 实现**（加入 `world_wiki_agent.py`，`LintIssue` 定义之后）：

```python
def lint_structural_issues(wiki: WorldWiki) -> List[LintIssue]:
    """确定性结构检查（无 LLM，零 token）：坏链接 + 孤立页。

    - 坏链接：links 指向不存在的页面标题。
    - 孤立页：有效出链与入链均为零的页面（坏链接不计入有效链接）；
      概况主页豁免（它是入口而非孤立内容）。
    """
    titles = {p.title for p in wiki.pages if p.title.strip()}
    inbound: Dict[str, int] = {t: 0 for t in titles}  # typing.Dict 已导入则直接用，否则补 import
    issues: List[LintIssue] = []
    outbound_valid: Dict[str, int] = {t: 0 for t in titles}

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
```

（`Dict` 需确认 `from typing import ...` 导入行补上；world_wiki_agent.py 当前只导入了 Callable/List/Optional/Tuple。）

**Step 4 运行验证通过**：同上命令，预期全绿（65 个测试）。

**Step 5 Commit：** `git add src/writing_assistant/world_wiki_agent.py tests/test_basic.py && git commit -m "feat: deterministic structural lint checks (broken links, orphan pages)"`

### Task L2: 三段式 lint() 管道（TDD）

**Objective:** 大 wiki 的 lint 改为 确定性检查 → 摘要初筛 → 疑似页深查；≤12 页回退单轮。

**Files:**
- Test: `tests/test_basic.py`（新增 `test_lint_two_round_pipeline`、`test_lint_small_wiki_single_call`，登记）
- Modify: `src/writing_assistant/world_wiki_agent.py`

**设计要点（实现者照此写码）：**

1. 新增初筛输出模型（置于 `_WikiEditorReview` 附近）：
```python
class _LintTriage(BaseModel):
    """lint 初筛输出：全局疑似问题 + 需要深查的页面名单。"""
    global_issues: List[LintIssue] = Field(default_factory=list, description="仅凭摘要即可确认的问题（如缺页、信息框矛盾）")
    suspect_pages: List[str] = Field(default_factory=list, description="需要全文深查的页面标题（必须来自目录）")
    note: str = Field(default="", description="一句话初筛结论")
```

2. 新增初筛提示词（仿照现有提示词风格，注意 `.format()` 只允许 `{digest}` 一个占位符，其余不得出现花括号）：
```python
_LINT_TRIAGE_PROMPT = """你是维基健康检查员的第一道筛查。你将看到世界wiki的目录与各页信息框摘要（无正文全文），请：

1. 仅凭摘要即可确认的问题，直接列入 global_issues：
   - 缺页：多个页面摘要都提及的重要事物（角色/地点/概念）没有自己的页面；
   - 信息框矛盾：不同页面信息框对同一事实的陈述互相冲突（如某角色一页标"存活"另一页称"已死亡"）。
2. 仅凭摘要无法判断、但值得细查的页面，把标题列入 suspect_pages（必须一字不差来自目录），例如：
   - 摘要暗示与其他页面可能矛盾、需要核对正文的页面；
   - 摘要过空/信息框过简、疑似占位页的角色或规则页面。
3. 不确定就不要报，初筛宁缺勿滥；suspect_pages 不超过 8 页。
4. note 写一句话初筛结论。

目录与信息框摘要：
{digest}"""
```

3. 新增深查提示词：
```python
_LINT_DEEP_PROMPT = """你是维基健康检查员。以下是初筛标记的疑似页面全文，请逐页核对正文，只报告真实存在的问题：
1. 潜在矛盾：这些页面之间（或与摘要结论）正文陈述互相冲突。
2. 内容问题：占位页（正文过简无实质信息）、正文与信息框矛盾。
只报告确认存在的问题并给出修复建议，不要凑数；没有问题就返回空 issues。"""
```

4. 改造 `lint()`（保留签名 `lint(wiki) -> LintReport`）：
```python
    LINT_SINGLE_CALL_MAX_PAGES = 12   # ≤此页数回退单轮整本 lint（沿用 _related_pages 惯例）
    LINT_DEEP_MAX_PAGES = 8           # 深查页数上限

    def lint(self, wiki: WorldWiki) -> LintReport:
        """健康检查：确定性结构检查 + 摘要初筛 + 疑似页深查（小 wiki 回退单轮整本）。"""
        if len(wiki.pages) <= self.LINT_SINGLE_CALL_MAX_PAGES:
            return self.lint_full(wiki)

        structural = lint_structural_issues(wiki)

        # 初筛：目录 + 各页信息框压缩摘要（无正文）
        digest_parts = [wiki.index_markdown(), "", "各页信息框："]
        for p in wiki.pages:
            info = json.dumps(p.infobox, ensure_ascii=False) if p.infobox else "{}"
            digest_parts.append(f"- {p.title}（{p.category}）{info}")
        digest = "\n".join(digest_parts)
        triage = self.client.structured_output(
            [{"role": "system", "content": _LINT_TRIAGE_PROMPT.format(digest=digest)},
             {"role": "user", "content": "请输出初筛结果。"}],
            _LintTriage, temperature=0.3,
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
                [{"role": "system", "content": _LINT_DEEP_PROMPT},
                 {"role": "user", "content": f"疑似页面全文：\n\n{pages_text}\n\n请输出深查报告。"}],
                LintReport, temperature=0.3,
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
```
（`json` 需在 world_wiki_agent.py 顶部补 `import json`。）

5. `lint_full()`（原逻辑原样保留，改名公开方法）：
```python
    def lint_full(self, wiki: WorldWiki) -> LintReport:
        """整本全文单次体检（原 lint 逻辑，深度体检模式 / 小 wiki 回退用）。"""
        messages = [
            {"role": "system", "content": _LINT_SYSTEM_PROMPT},
            {"role": "user", "content": f"世界wiki 全文：\n\n{wiki.to_markdown()}\n\n请输出健康检查报告。"},
        ]
        return self.client.structured_output(messages, LintReport, temperature=0.3)
```

**Step 1 写失败测试**（mock 参照既有 `_FixMock` 模式，按 model_class 分支返回夹具）：

```python
def test_lint_two_round_pipeline():
    """大 wiki（>12 页）走三段式：结构检查 + 初筛 + 深查合并去重。"""
    from writing_assistant.world_wiki_agent import _LintTriage, LintReport as _LR, LintIssue as _LI

    wb = _build_test_wiki()
    for i in range(10):  # 扩充到 15 页，触发三段式
        wb.upsert_page(WikiPage(title=f"角色{i}", category="角色", content=f"第{i}位。", links=["雾都"]))

    class _LintMock:
        calls = []
        def structured_output(self, messages, model_class, temperature=0.4, max_tokens=None):
            self.calls.append(model_class.__name__)
            if model_class.__name__ == "_LintTriage":
                return _LintTriage(
                    global_issues=[_LI(page_title="", issue="缺页：雾核守卫", suggestion="新建页面")],
                    suspect_pages=["林朔", "幻觉页名"],  # 幻觉页名应被过滤
                    note="初筛发现 1 个缺页",
                )
            return _LR(issues=[_LI(page_title="林朔", issue="正文与信息框矛盾", suggestion="统一")], summary="深查完成")

    mock = _LintMock()
    report = WorldWikiAgent(mock).lint(wb)
    assert mock.calls == ["_LintTriage", "LintReport"], f"调用序列不符：{mock.calls}"
    types = [i.issue for i in report.issues]
    assert any("缺页" in t for t in types)
    assert any("矛盾" in t for t in types)
    assert not any("幻觉页名" in i.page_title for i in report.issues), "幻觉页名应被过滤"
    assert report.summary == "深查完成"
    print("✅ lint 三段式管道正常")


def test_lint_small_wiki_single_call():
    """≤12 页小 wiki 回退单轮整本 lint，行为不变。"""
    wb = _build_test_wiki()  # 5 页

    class _FullMock:
        calls = []
        def structured_output(self, messages, model_class, temperature=0.4, max_tokens=None):
            self.calls.append(model_class.__name__)
            # 断言整本全文仍在 prompt 中（回退路径特征）
            assert "世界wiki 全文" in messages[1]["content"]
            return LintReport(issues=[], summary="健康")

    mock = _FullMock()
    report = WorldWikiAgent(mock).lint(wb)
    assert mock.calls == ["LintReport"], f"小 wiki 应只调一次：{mock.calls}"
    assert report.summary == "健康"
    print("✅ lint 小 wiki 单轮回退正常")
```

**Step 2 运行验证失败**：预期 FAIL — `ImportError: _LintTriage` / `AttributeError: lint_full`。

**Step 3 实现**（按上方设计要点 1-5）。

**Step 4 运行验证通过**：全绿（67 个测试）。

**Step 5 Commit：** `git commit -m "feat: three-stage lint pipeline (structural + triage + deep) for large wikis"`

### Task L3: 疑似为空时跳过早查的分支测试（TDD，小）

**Objective:** 初筛无疑似页且无全局问题时，不发第二次 LLM 调用（省一次费用）。

**Step 1 测试：**
```python
def test_lint_triage_empty_skips_deep():
    """初筛全净时跳过早查，只保留确定性结构问题。"""
    from writing_assistant.world_wiki_agent import _LintTriage
    wb = _build_test_wiki()
    for i in range(10):
        wb.upsert_page(WikiPage(title=f"角色{i}", category="角色", content=f"第{i}位。", links=["雾都"]))

    class _CleanMock:
        calls = []
        def structured_output(self, messages, model_class, temperature=0.4, max_tokens=None):
            self.calls.append(model_class.__name__)
            return _LintTriage(global_issues=[], suspect_pages=[], note="初筛全净")

    mock = _CleanMock()
    report = WorldWikiAgent(mock).lint(wb)
    assert mock.calls == ["_LintTriage"], "无疑似页不应发起深查"
    assert report.summary == "初筛全净"
    print("✅ lint 初筛全净跳过早查正常")
```
**Step 2-4：** 先跑（当前实现已满足则直接绿——若为绿则作为特性锁定测试保留，不算违规 TDD 的「防回归测试」）；commit `test: lock lint skip-deep behavior when triage is clean`。

### Task L4: GUI「深度体检」开关 + 缓存 key 加模式维度

**Objective:** 用户可选择旧版整本深度体检；不同模式的报告缓存互不污染。

**Files:**
- Modify: `app.py`（行 1960-1981 linting 分支；行 635-638 session 初始化区）

**Step 1:** session 初始化区（`wiki_lint_report`/`wiki_lint_version` 附近）加：
```python
if "wiki_lint_deep" not in st.session_state:
    st.session_state.wiki_lint_deep = False
```

**Step 2:** linting 分支内，`report = ...` 读取之前加开关与模式化缓存：
```python
    st.checkbox("深度体检（整本逐字检查，更慢更费 token）", key="wiki_lint_deep")
    mode = "deep" if st.session_state.wiki_lint_deep else "fast"
    report = st.session_state.get("wiki_lint_report")
    report_key = st.session_state.get("wiki_lint_version", (-1, ""))
    if report is None or report_key != (wb.version, mode):
        try:
            with st.spinner("🩺 正在健康检查（孤立页/缺页/交叉引用/矛盾）..."):
                report = get_wiki_agent().lint_full(wb) if mode == "deep" else get_wiki_agent().lint(wb)
            st.session_state.wiki_lint_report = report
            st.session_state.wiki_lint_version = (wb.version, mode)
            record_action(
                action="世界wiki体检",
                input_summary=f"v{wb.version} · {wb.stats()['pages']}页 · {mode}",
                output_summary=f"{len(report.issues)} 条问题",
            )
        except Exception as e:
            ...
```
（`wiki_lint_version` 初值 `-1` 改为 `(-1, "")` 元组，初始化区同步。）

**Step 3 验证：** `env -u PYTHONPATH .venv/Scripts/python.exe -c "import ast; ast.parse(open('app.py', encoding='utf-8').read())"` 语法通过；全量测试无回归；streamlit 启动冒烟（随 V1 一起做）。

**Step 4 Commit：** `git commit -m "feat: deep-lint toggle in GUI, cache keyed by (version, mode)"`

### Task L5: 文档同步

**Files:**
- Modify: `README.md` 体检一条 → 「体检：快速模式（确定性结构检查 + 摘要初筛 + 疑似页深查，省 token）为默认；可勾选深度体检整本逐字检查」。
- Modify: `AGENTS.md`/`CLAUDE.md` 中 `lint()` 整本进 prompt 的 token 热点描述 → 改为三段式说明（**受保护文件，先请用户批准**，与 Task V2 合并为一次批准请求）。

**验证:** `grep -n "token 热点\|整本" README.md CLAUDE.md AGENTS.md` 语境均为新描述。

### Task L6: 实测对比验证（需 API Key，人工）

**Objective:** 用真实 wiki 验证 token 节省与召回折中。

**Step 1:** 取一份现有大 wiki（`data/works/*/wiki/` 下任一 >12 页的作品）。
**Step 2:** 同一 wiki 分别跑 `lint()` 与 `lint_full()`：
   - 记录两次调用的 prompt 字符数（在 mock/日志中打印 `len(messages[*]['content'])` 求和），计算节省比例——预期 ≥60%。
   - 对比两份报告的问题重合度：结构问题（坏链接/孤立页）两者应一致（lint 确定性检出，lint_full 依赖 LLM 可能漏）；语义问题人工抽检是否漏报。
**Step 3:** 若快速模式漏报明显（如整页矛盾漏检），调整：`LINT_DEEP_MAX_PAGES` 上调、初筛 digest 每页附加正文前 100 字，然后重测。
**Step 4:** 结果写入 commit message / PR 描述。

---

## 执行顺序与依赖

```
V1（冒烟，无代码）         ── 随时可做，需 streamlit 启动
V2（受保护文档同步）       ── 需用户批准文件写入
L1（结构检查）             ── 先做，后续任务依赖
L2（三段式管道）           ── 依赖 L1
L3（空初筛跳过早查）       ── 依赖 L2
L4（GUI 开关）             ── 依赖 L2（lint_full 公开方法）
L5（文档）                 ── 依赖 L2/L4 完成；受保护文件同 V2 一起批准
L6（实测对比）             ── 最后，需 API Key
```

## 全局验证清单

- [ ] `env -u PYTHONPATH PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe tests/test_basic.py` → 全绿（基线 64 → 完成后 68 个测试）
- [ ] 新测试均已登记到 `__main__` 列表
- [ ] `streamlit run app.py` 启动无 traceback；体检页快速/深度两模式各跑一次（有 Key 时）
- [ ] 小 wiki（≤12 页）lint 行为与改造前完全一致（单轮、整本进 prompt）
- [ ] L6 实测：token 节省 ≥60%，结构问题零漏报

## 风险、折中与开放问题

1. **召回率折中（核心风险）：** 快速模式对「仅正文可见的矛盾」检出依赖初筛页名单质量。对策：确定性结构检查零召回损失；初筛 digest 含信息框全文 + 一行摘要；`lint_full` 保留为深度体检；L6 实测把关，不达标则 digest 附加正文前 100 字。
2. **行为变更面：** 默认 lint 输出措辞会变（结构问题文案由 LLM 自由发挥变为固定文案）——`fix_lint_issues` 按 (page_title, issue) 排队修复，不受文案变化影响，已核对其消费方式（tests/test_basic.py:1534-1597）。
3. **幻觉页名：** 初筛可能返回不存在的页面标题——已在设计中确定性过滤（`suspects` 白名单 + 上限 8）。
4. **session key 类型变更：** `wiki_lint_version` 从 int 变元组，旧会话残留值会导致一次多余的重检（无害，自检通过即刷新）。
5. **开放问题：** `LINT_SINGLE_CALL_MAX_PAGES=12` 与 `LINT_DEEP_MAX_PAGES=8` 为经验值，L6 实测后可调。
