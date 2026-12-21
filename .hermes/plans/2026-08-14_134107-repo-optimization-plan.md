# 写作助理 Agent 仓库优化计划

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** 消除文档漂移、修复已知代码缺陷、将测试迁移到 pytest 自动收集、拆分 2558 行的 app.py 单体，并补齐 lint/CI 工程化短板。

**Architecture:** 不改变任何运行时行为与 Agent 架构；优化分四个独立阶段推进——文档同步（纯文档，零风险）→ 测试工作流（pytest 化）→ 代码小修复（定点 defect fix）→ 结构性重构（app.py 拆分 + token 热点优化）。每个阶段独立交付、独立验证，可任意阶段叫停。

**Tech Stack:** Python 3.10+ / Streamlit / Pydantic / openai SDK / python-docx / ddgs / pytest（新增 dev 依赖）/ ruff（新增 dev 依赖）。

---

## 现状摘要（2026-08-14 实测，含证据）

### A. 文档漂移（三份文档均与代码不一致）

| 文档 | 过时点 | 证据 |
|------|--------|------|
| `README.md` | 项目结构图仍列 `tools.py`（已合并入 `agents.py`）；缺 world_wiki 系列、simulation_agent、council_agents、cocreation_agent、reference_agent、style_distiller、work_store 共 8 个模块；核心功能清单缺世界wiki/世界推演/集群审议/共创续写/同人模式/二重身/作品repo 七大功能；技术栈写 `duckduckgo-search`，`requirements.txt` 实际为 `ddgs` | README.md:123-138 vs `search_files src/` 实际列表 |
| `CLAUDE.md` | 全文仍用旧名「世界书 / WorldBook」（git log 显示已改名 WorldWiki）；依赖关系图列 `world_book.py`/`world_book_validators.py`/`world_book_agent.py`（文件已不存在）；「测试覆盖 31 个测试函数」实际 62 个；models 清单 15 个，实际 20+；数据流图仍是 WorldBookAgent | CLAUDE.md:486-565 vs 实际代码 |
| `AGENTS.md` | 「app.py 单体 2037 行」实际 2558 行；「63 个测试函数」实际 62 个（`grep -c "^def test_" tests/test_basic.py` = 62）；依赖清单写 `duckduckgo-search` 而 `requirements.txt` 为 `ddgs`；未覆盖最新功能 | AGENTS.md:33,48,58 vs 实测 |

### B. 测试工作流缺陷

- `tests/test_basic.py` 的 62 个测试函数在 `__main__` 块中**手工逐个列出调用**——新增测试若忘记加进列表将静默不执行（已发生过的风险模式）。
- `.venv` 内**未安装 pytest**（实测 `.venv/Scripts/python.exe -m pytest --version` → No module named pytest），但 `tests/__pycache__` 存在 `cpython-311-pytest-7.4.4.pyc`，说明历史上用系统 Python + pytest 跑过，环境不统一。
- Windows GBK 控制台需 `PYTHONIOENCODING=utf-8` 才能跑测试（AGENTS.md 已记录），目前靠人记。
- `outputs/.gitkeep` 在 `.gitignore` 中被引用但**文件不存在**；fresh clone 后 `outputs/` 目录不存在，`test_docx_io` 写 `outputs/test_output.docx` 可能 FileNotFoundError（待验证，见 Task B4）。

### C. 代码缺陷（小修）

- `DocumentMemory.record()`（`src/writing_assistant/memory.py:77-94`）只 append 不封顶——长时间会话 `memory.json` 无限膨胀。
- `DocumentMemory.replace_selection()`（`memory.py:108-117`）用 `str.replace(..., 1)` 替换**首次匹配**——选中段落在文档中重复出现时误替换前面的出现（AGENTS.md 已标注此风险）。
- `probe_issue.py` 是一次性调试探针，躺在仓库根目录。
- `world_wiki_agent.lint()`（`src/writing_assistant/world_wiki_agent.py:624-628`）将整本 wiki `to_markdown()` 注入单次 prompt——大 wiki 时是 token 热点（AGENTS.md 已标注）；`generate()` 同理。

### D. 架构债（大工程）

- `app.py` 2558 行单体，425 处 `st.session_state` 引用、22 处 `except Exception`；session state 初始化分散在至少 3 处（行 628 世界wiki 初始化区、行 851 Session State 初始化区、侧边栏各处）。
- 无 linter / formatter / CI 配置（AGENTS.md 明确「不要臆造」——本计划提议新增，属优化而非事实陈述）。

---

## 阶段 A：文档同步（零风险，先行）

### Task A1: 重写 README.md 功能清单与项目结构

**Objective:** 让 README 反映真实功能集与目录结构。

**Files:**
- Modify: `README.md`

**Step 1:** 核心功能清单补齐七项：世界wiki（WorldWiki）、世界推演（WorldSimulation）、集群审议（EditorCouncil）、共创续写（CoCreation）、同人模式（Reference）、二重身（StyleSkill）、作品repo（WorkStore）。每项一行简介，措辞与 AGENTS.md 项目概览对齐。

**Step 2:** 项目结构图更新为真实文件树（以 `search_files src/` 结果为准），删除 `tools.py`，补入全部 `world_wiki*.py`、`simulation_agent.py`、`council_agents.py`、`cocreation_agent.py`、`reference_agent.py`、`style_distiller.py`、`work_store.py`、`src/ui/nasa_punk.py`、`启动写作助理.bat`、`一键安装.bat`、`使用说明.txt`。

**Step 3:** 技术栈 `duckduckgo-search` 改为 `ddgs`（保留说明：无 ddgs 时代码回退 `duckduckgo_search`，见 `search_tool.py:37-57`）。

**Step 4:** 快速开始一节补充面向小白的入口：「Windows 用户可先看 `使用说明.txt`（一键安装.bat / 启动写作助理.bat）」。

**验证:** 人工对照 `src/writing_assistant/` 实际文件列表逐一核对结构图；`git diff README.md` 复查无删错。

### Task A2: 重写 CLAUDE.md 过时章节

**Objective:** 消除 WorldBook→WorldWiki 改名造成的全文漂移。

**Files:**
- Modify: `CLAUDE.md`（行 486-565 数据流图/依赖关系/测试覆盖三节必须重写；全文检索替换残留「世界书」「world_book」表述，但 2026-07-16 重构变更记录属历史档案，保留原文并加一行注明「下文 WorldBook 已于后续版本改名 WorldWiki」）

**Step 1:** 依赖关系图按 AGENTS.md:90 的自下而上依赖方向重写（该描述已核实与代码一致）。

**Step 2:** 数据流图 WorldBookAgent → WorldWikiAgent，补三智能体 Redteam 循环之外的 wiki 维护/推演/审议/共创四条路径。

**Step 3:** 测试覆盖节更新为 62 个测试函数的现状分类（从 `tests/test_basic.py` 的 `__main__` 调用列表抄名）。

**Step 4:** models 清单补齐：`EditorReview`/`CouncilReport`/`CoCreationTurn`/`StateChange`/`SceneBeat`/`SceneBeatProposal`/`SimulationResult`/`LintIssue`/`LintReport`/`WikiUpdate`（对照 `__init__.py` 导出列表）。

**验证:** `grep -n "world_book\|世界书" CLAUDE.md` 只剩历史记录区；模型数与 `__init__.py` 导出数一致。

### Task A3: 校正 AGENTS.md 数字与依赖名

**Objective:** 三处事实性修正。

**Files:**
- Modify: `AGENTS.md`（行 33 依赖 `duckduckgo-search`→`ddgs`；行 48/87/117/119「63 个」→「62 个」；行 58「2037 行」→「2558 行（2026-08 实测，持续增长）」）

**验证:** `grep -n "2037\|63 个\|duckduckgo-search" AGENTS.md` 无残留（duckduckgo-search 仅允许出现在 search_tool 回退说明语境）。

### Task A4: 建立文档防漂移约定

**Objective:** 防止再次漂移。

**Files:**
- Modify: `AGENTS.md` 末尾追加一节「文档同步义务」：改 run() 签名/新增模块/改依赖时，必须同 PR 更新 README 结构图 + AGENTS.md + CLAUDE.md 对应速查节；测试函数总数以 `grep -c "^def test_" tests/test_basic.py` 为准。

**验证:** 文档评审通过。

---

## 阶段 B：测试工作流（pytest 化）

### Task B1: 新增 requirements-dev.txt 并安装 pytest

**Objective:** 测试依赖与运行依赖分离，venv 内可用 pytest。

**Files:**
- Create: `requirements-dev.txt`

```
-r requirements.txt
pytest>=7.4
```

**Step 1:** 写文件。
**Step 2:** 运行 `.venv/Scripts/python.exe -m pip install -r requirements-dev.txt`。
**验证:** `.venv/Scripts/python.exe -m pytest --version` 输出版本号。

### Task B2: 改造 test_basic.py 支持 pytest 自动收集

**Objective:** 新增测试函数不再需要手工登记到 `__main__` 列表。

**Files:**
- Modify: `tests/test_basic.py`（`__main__` 块，文件末尾约 60 行）

**Step 1:** 将 `__main__` 块中 62 个手工调用替换为自动发现：

```python
if __name__ == "__main__":
    import traceback
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
            except Exception:
                failures += 1
                print(f"❌ {name} 失败")
                traceback.print_exc()
    if failures:
        sys.exit(1)
    print("\n🎉 基础测试全部通过")
```

（保持「python tests/test_basic.py 直接运行」的现有用法不变，同时 pytest 天然可按 `test_` 前缀收集。）

**Step 2:** 用 venv pytest 运行：`PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest tests/test_basic.py -v`。
**预期:** 62 passed。

**Step 3:** 用旧方式回归：`.venv/Scripts/python.exe tests/test_basic.py`。
**预期:** 输出「🎉 基础测试全部通过」，exit 0。

**Step 4:** Commit：`test: enable pytest auto-collection for test_basic.py`

### Task B3: 新增 pytest.ini / conftest.py 固化编码与路径

**Objective:** 消除「Windows 下必须记得设 PYTHONIOENCODING」的人工步骤。

**Files:**
- Create: `pytest.ini`（或 `pyproject.toml` 的 `[tool.pytest.ini_options]`，本仓库无 pyproject，用独立 pytest.ini 更符合现状）

```ini
[pytest]
testpaths = tests
addopts = -v
```

- Create: `tests/conftest.py`

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

# Windows GBK 控制台防 emoji UnicodeEncodeError
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
```

并把 `test_basic.py:7` 的 `sys.path.insert` 保留（直接运行模式仍需要）。

**验证:** 不设任何环境变量，直接 `.venv/Scripts/python.exe -m pytest tests/ -v` → 62 passed 且无 UnicodeEncodeError。

### Task B4: 修复 outputs/ 目录 fresh-clone 缺失隐患

**Objective:** fresh clone 后测试不因 `outputs/` 不存在而失败。

**Files:**
- Create: `outputs/.gitkeep`（空文件）
- Modify: `tests/test_basic.py` `test_docx_io`/`test_docx_paragraph_symmetry`：写文件前 `Path("outputs").mkdir(exist_ok=True)`（防御双保险）

**Step 1（先证伪/证实隐患）:** `git stash -u` 后在临时目录 `git clone . /tmp/fresh && cd /tmp/fresh && .venv 跑 test_docx_io`，观察是否 FileNotFoundError。若未复现（python-docx 或 DocxIO 已建目录），则只做 .gitkeep 不做测试改动，并在计划备注实际结论。
**Step 2:** 按结论实施。
**验证:** fresh clone 场景测试通过；`git ls-files outputs/` 显示 `.gitkeep`。

### Task B5: 更新测试文档

**Files:**
- Modify: `README.md` 🧪 测试节、 `AGENTS.md` 测试说明节
- 新命令：`pip install -r requirements-dev.txt` + `pytest tests/ -v`；保留旧命令作为无 pytest 时的后备。

**验证:** 文档命令逐一实跑。

---

## 阶段 C：代码小修复（每个独立交付）

### Task C1: DocumentMemory.history 加上限（TDD）

**Objective:** 操作历史滚动封顶，防止 memory.json 无限膨胀。

**Files:**
- Test: `tests/test_basic.py`（新增 `test_history_size_cap`）
- Modify: `src/writing_assistant/memory.py`（`record()` 与 `__init__`）

**Step 1 写失败测试：**

```python
def test_history_size_cap():
    """操作历史应有上限，超限滚动丢弃最旧记录。"""
    memory = DocumentMemory()
    for i in range(300):
        memory.record(action=f"a{i}")
    assert len(memory.history) <= 200, f"history 未封顶：{len(memory.history)}"
    assert memory.history[-1]["action"] == "a299"
    print("✅ history 上限滚动正常")
```

**Step 2:** `pytest tests/test_basic.py::test_history_size_cap -v` → FAIL（当前 300 条全保留）。

**Step 3 实现：** `DocumentMemory.__init__` 增加常量 `HISTORY_MAX = 200`；`record()` append 后 `self.history = self.history[-self.HISTORY_MAX:]`。

**Step 4:** 同命令 → PASS；全量 `pytest tests/ -v` 无回归（注意：既有测试若有依赖 history 全量保留的断言需检查——`test_document_memory` 只比较序列化前后一致，安全）。

**Step 5:** Commit：`fix: cap DocumentMemory history at 200 entries`

### Task C2: replace_selection 精确匹配（TDD）

**Objective:** 选中段落重复出现时，替换「用户实际选中的那次」而非首次匹配。

**背景约束:** Streamlit 无法拿到光标偏移（README 已注明），当前 API 无位置信息。**务实方案（YAGNI）：** 不引入位置参数，改为「多次匹配时拒绝替换并返回可区分的结果」，由 GUI 提示用户扩大选区——把静默误改变为显式失败。

**Files:**
- Test: `tests/test_basic.py`（新增 `test_replace_selection_ambiguous`）
- Modify: `src/writing_assistant/memory.py:108-117`
- Modify: `app.py` 中「替换原文」调用点（约行 2310-2546 结果甲板区，需 grep `replace_selection` 定位）

**Step 1 写失败测试：**

```python
def test_replace_selection_ambiguous():
    """选中段落在文档中出现多次时不应静默替换首次匹配。"""
    memory = DocumentMemory()
    memory.update_document("重复句。中间内容。重复句。", filename="t.txt")
    memory.update_selected("重复句。")
    ok = memory.replace_selection("新句。")
    assert ok is False, "多次匹配应拒绝替换"
    assert memory.document_text.count("重复句。") == 2, "文档不应被改动"
    print("✅ 重复选区拒绝替换正常")
```

**Step 2:** 运行 → FAIL（当前会替换首个）。

**Step 3 实现：** `replace_selection` 开头加 `if self.document_text.count(self.selected_text) > 1: return False`；app.py 调用点在 `ok is False` 分支的提示文案区分「未找到」与「多次匹配」——需要 `replace_selection` 返回三态（如 `Literal["ok","not_found","ambiguous"]`）或新增 `count_selection()` 辅助方法让 GUI 先查数量。倾向后者（改动最小，不破坏现有 True/False 契约）：

```python
def count_selection(self) -> int:
    """选中段落在文档中的出现次数。"""
    if not self.selected_text:
        return 0
    return self.document_text.count(self.selected_text)
```

GUI：`count_selection() > 1` 时 `st.warning("选中段落在文档中出现多次，请扩大选区以唯一定位")` 且不调用替换。

**Step 4:** 两个测试 PASS；全量回归。

**Step 5:** Commit：`fix: reject ambiguous selection replacement`

### Task C3: 处置 probe_issue.py

**Files:**
- Move: `probe_issue.py` → `scripts/probe_issue.py`（Create 新位置 + `git mv`）
- Modify: `AGENTS.md` 行 50 路径引用

**验证:** `.venv/Scripts/python.exe -c "import ast; ast.parse(open('scripts/probe_issue.py',encoding='utf-8').read())"` 语法完好；`git log --follow` 保留历史。

### Task C4: world_wiki_agent.lint() token 热点改造（设计先行，可选）

**Objective:** 大 wiki 体检不再整本进 prompt。

**方案:** 复用已有的「目录+相关页」模式（`refine()` 已用）：lint 第一轮只送 `index_markdown()` 目录 + 各页 infobox 摘要（不含正文），LLM 返回可疑页 id 列表；第二轮只对可疑页送全文细查。预估 token 从 O(全文) 降为 O(目录+可疑页)。

**Files:**
- Test: `tests/test_basic.py`（mock client 验证两轮调用结构与短文档回退）
- Modify: `src/writing_assistant/world_wiki_agent.py:624` 起的 `lint()`

**风险:** 体检召回率可能下降（正文里的矛盾第一轮看不到）。**对策：** infobox 摘要中保留每页前 100 字；保留旧的单轮 lint 为 `lint_full()`，GUI 默认新轮、提供「深度体检」开关——行为变更需用户可控。

**验证:** mock 测试 + 实测一份大 wiki 对比两份报告的问题重合度（人工抽检）。

**注:** 此 Task 涉及行为变更，排在所有零风险项之后；若用户不接受召回率折中，可降级为仅记录 token 用量日志。

---

## 阶段 D：app.py 拆分（最大工程，独立排期）

**原则:** 纯移动代码，不改行为；每拆一块跑一次全量测试 + 手工冒烟 `streamlit run app.py`。

### Task D1: 统一 session state 初始化

**Files:**
- Create: `src/ui/state.py`（`init_session_state()` 集中初始化全部 30+ key）
- Modify: `app.py` 行 628-651、851-929 及侧边栏散落的 `if "x" not in st.session_state` 块

**Step 1:** 从 app.py 全文 `grep -n "session_state" app.py` 清单整理 key 表（当前 425 处引用，去重后约 30+ key）。
**Step 2:** 写 `init_session_state()`，在 app.py 顶部（页面配置后）单次调用。
**Step 3:** 删除散点初始化。
**验证:** 全量测试 + 手工冒烟各功能开关。

### Task D2: 拆出侧边栏模块

**Files:**
- Create: `src/ui/sidebar.py`（全局配置/文档操作/作品库/世界wiki/同人/二重身六个区段，对应 app.py 行 398-850）
- Modify: `app.py`

**验证:** 冒烟 + 测试。

### Task D3: 拆出阶段状态机处理模块

**Files:**
- Create: `src/ui/stages.py`（理解对齐/协作流水线三阶段/共创/世界wiki UI/同人 UI/二重身 UI，对应 app.py 行 984-2309 的处理与 UI 区）
- Modify: `app.py`

**验证:** 重点手工回归：理解对齐纠偏流、协作打回 Redteam 循环、wiki 编辑三 tab、共创对话轮次。

### Task D4: 拆出结果甲板与日志

**Files:**
- Create: `src/ui/decks.py`（app.py 行 2310-2558：结果甲板/任务日志/自动保存尾段）
- Modify: `app.py` —— 最终目标 app.py ≤ 400 行，只做页面配置 + 初始化 + 组装。

**验证:** 全量测试 + 完整冒烟清单（上传 docx/设定评价/生图/优化替换/续写/三智能体/共创/wiki 全流程/快照恢复/记忆导出导入）。

**风险:** Streamlit 的 keyed widget 与 rerun 语义对代码组织敏感（`sync_editor_widget` 的 pending 机制依赖「下轮脚本开头应用」）。拆分必须保持现有执行顺序，移动时逐段对照原行号；每 Task 单独 commit 以便 bisect。

---

## 阶段 E：工程化（可选，末尾）

### Task E1: 引入 ruff

**Files:**
- Modify: `requirements-dev.txt` 加 `ruff`
- Create: `ruff.toml`（`line-length = 110`，`select = ["E","F","W","I"]`，先不开 pycodestyle 严格项）

**Step 1:** `ruff check src/ app.py tests/` 出基线报告；只修 F 类（未用导入/未定义名）真实问题，E/W 格式类用 `ruff format` 一次性处理或加 `# noqa` 基线。
**验证:** `ruff check` 无 F 类；全量测试无回归。

### Task E2: GitHub Actions CI（或本地 pre-push 脚本）

**Files:**
- Create: `.github/workflows/test.yml`（push/PR 触发：setup-python 3.11 + pip install -r requirements-dev.txt + pytest tests/ + ruff check）
- 若不想上 GitHub：Create `scripts/check.sh`（pytest + ruff 一把梭），文档化。

**验证:** CI 绿 / 脚本 exit 0。

---

## 执行顺序与依赖

```
A1-A4（文档）        ─┐ 零风险，立即做
B1-B5（pytest 化）   ─┤ 依赖 A 无；C/D/E 的测试验证依赖 B
C1-C3（小修）        ─┤ 依赖 B（用 pytest 跑 TDD）
C4（lint 热点）      ─┤ 行为变更，需用户确认后做
D1-D4（app.py 拆分） ─┘ 依赖 B + C；工作量大，独立排期
E1-E2（工程化）      ── 任意时刻可做，建议最后
```

## 全局验证清单

- [ ] `PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest tests/ -v` → 全绿（当前基线 62 个，随新增测试增长）
- [ ] `.venv/Scripts/python.exe tests/test_basic.py` 旧用法仍可用
- [ ] `streamlit run app.py` 手工冒烟：上传/评价/生图/优化替换/续写/协作/共创/wiki/快照
- [ ] `grep -rn "world_book\|tools.py" README.md CLAUDE.md AGENTS.md` 只剩历史档案区
- [ ] git 每个 Task 一个 commit，可随时回滚

## 风险、折中与开放问题

1. **C4 召回率折中**：两轮 lint 可能漏掉仅正文可见的矛盾 → 需要用户决定是否接受，或保留双模式开关。
2. **D 阶段 Streamlit 语义风险**：widget key 锁定、rerun 时序、`st.cache_resource` 作用域在拆文件后必须逐一验证 → 每个子任务单独 commit + 冒烟。
3. **B2 自动发现的副作用**：`sorted(globals())` 会改变测试执行顺序（当前是手工列表顺序）。现有测试均为独立纯数据构造（AGENTS.md 确认无共享状态），风险低，但需在 B2 验证步骤里确认全绿。
4. **开放问题**：是否需要 `pyproject.toml` 正式打包？（现状为非打包项目，YAGNI 建议不做。）是否上 GitHub CI 还是本地脚本？（E2 二选一，取决于仓库是否推送远端。）
5. **docs 语言**：README/AGENTS/CLAUDE 均为中文，新增内容保持中文；commit message 沿用现有中英混合风格（git log 可见）。
