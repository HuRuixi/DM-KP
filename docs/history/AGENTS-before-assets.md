> 历史快照，仅用于查阅旧项目背景及写作模块历史。命令、测试数量、接口与待办均可能过期。当前开发约定见 [AGENTS.md](../../AGENTS.md)。

# AGENTS.md — 写作助理 Agent

> 供 AI 编码代理阅读的项目说明。已更新至 DM-KP Web 单人跑团平台（2026-12-21）。平台契约见 `docs/PLATFORM_SPEC.md`。

---

## 项目概览

已由原 Streamlit 写作助理转型为 **FastAPI + React/TypeScript Web 单人跑团平台**（DM/KP + 可选 AI 同伴 + 可插拔规则集 CoC 7e / D&D 5e-lite / Cyberpunk RED / Cyberpunk RED（2049） / Freeform），并将写作助理整合为 **写作工坊 Studio**（`/studio/*` 与 `/api/studio/*`）。原有 Streamlit 入口 `app.py` / `trpg_app.py` 保留可用。

基于 DeepSeek API（OpenAI 兼容接口）的中文写作辅助工具，Streamlit Web GUI 单体应用，非打包项目（无 pyproject.toml / setup.py）。核心能力：

- **.docx 文档编辑器**：上传 / 编辑 / 下载 Word 文档。
- **设定评价**：对整篇文档做坦率、专业的设定评审。
- **文生图提示词**：对「选中段落」生成 Midjourney / GPT-Image 提示词。
- **写作优化**：优化选中段落并可一键替换原文。
- **自动续写**：读取文档末尾上下文续写，带 Reflection 循环 + 符号逻辑校验。
- **三智能体协作写作**：ResearchAgent（DuckDuckGo 联网调研）→ PlotAgent（情节编排）→ LanguageAgent（语言润色）流水线，每阶段产物可由用户审阅编辑；成文送用户审阅，被打回时 RedteamAgent 结合用户意见挑刺，LanguageAgent 按审稿报告修改后再次送审。
- **世界推演（WorldSimulation）**：以世界wiki规则为逻辑公理、KG 为系统初始状态，LLM 逐拍提议候选场景节拍（含确定性状态补丁），符号校验 + 戏剧性评分双重剪枝的束搜索推演，轨迹作为 PlotAgent 前置增强注入（侧边栏开关，默认关闭）。
- **集群审议（EditorCouncil）**：多位编辑 Agent 从不同角度并行审阅整篇文档，主编聚合输出综合评价报告；其「改写指导」可缓存并自动注入协作改写。
- **共创续写（CoCreation）**：chatbot 对话式共创，每轮「用户走向提示 → 三智能体成文 → 用户可编辑文段」，编辑操作后台记录并纳入后续上下文。
- **世界wiki（WorldWiki）**：维基百科式设定知识库（llm-wiki 模式）：每个条目一页（信息框+Markdown 正文+交叉链接），类别含概况/角色/地点/规则/科技/组织/事件/概念；**页面格式统一**（首段无标题导语+小节一律 `###` 三级标题，`normalize_content_format` 在构造与 upsert 时强制归一，各撰写 prompt 同步硬约束）；摄入为多智能体「规划→并行撰写（每页 600-1000 字，独占输出预算突破 maxtoken）→主编聚合（概况综合+链接补丁）」，短文档自动回退单调用；对话维护（只送目录+相关页，返回变更页集）、体检、「🔄更新」增量维护（来源锚点 len+MD5 检测新增文本）、「⚡天意干预/设定直出」（设定文本作为 canon 增量重构：冲突以设定为准，未涉及卡片保留，复用三阶段管线，预填设定甲板文本+执行时存回，支持 .txt/.md/.docx 上传）；维护 Agent 可经 WikiUpdate.deleted_pages 彻底删除页面；体检报告每条问题可排入修复队列、「🛠️统一修复」单次 LLM 调用批量完成（省 token，修复后自动重新体检）；信息框编译 KG 驱动符号校验；支持整本 Markdown 浏览与人工编辑（可逆序列化）；旧版世界书 JSON 自动迁移。
- **同人模式**：检索或提炼参考作品（原著）设定，作为上下文注入各创作 Agent。
- **二重身**：把写作风格蒸馏为可复用 skill，按作者持久化到 `data/styles/`，全局激活后注入各创作 Agent。
- **符号逻辑校验**：基于轻量级知识图谱检查角色生死一致性、能力边界、世界规则冲突、时间线矛盾。
- **上下文记忆**：文档 / 设定 / 知识图谱 / 操作历史可导出 / 导入 JSON。
- **作品repo（WorkStore）**：多作品持续化维护——每作品独立目录（document.txt + memory.json + wiki/ Markdown 文档集合 + snapshots/），注册表管理激活作品；启动自动加载、切换自动保存、脏检查自动落盘、节流自动快照（>500字或>30分钟，自动快照只保留最新一份）+ 手动快照（不限量，可恢复/任意删除）；wiki 新鲜度联动（落后提示一键更新）。
- **TRPG 并行系统（src/trpg + trpg_app.py）**：借鉴 SillyTavern 的桌面角色扮演多智能体——DM Agent 主持旁白并产出 SessionPatch 状态补丁（确定性写入游戏变量），多角色 Agent 依 CharacterCard（ST v2 精简：description/personality/first_mes/mes_example/talkativeness/depth_prompt）扮演；发言调度四策略（natural 点名>积极性掷骰>兜底 / list 轮序 / pooled 圆桌 / manual 指定）+ 防串戏 group nudge 与截断；世界wiki 记忆设定与人物/地点状态，开团即按战役背景与角色卡摄入生成初始 wiki（或从作品repo 导入作品 wiki，会话内独立演进），并可将跑团 wiki 沉淀回作品repo（新建/覆盖作品）；维护链路统一标题近似归并防重复页、天意/更新强制携带概况页，每 N 回合经 update_from_text 增量演进；骰子引擎（1d4~1d100）结果作为 system 消息入史供 DM 裁量；会话持久化于 `data/trpg/`（session.json + messages.jsonl + wiki/）；GUI 含 wiki 检查入口（按类别/页面浏览 + 人工修订正文）与「⚡设定直出」角色卡锻造（自由文本设定 → LLM 结构化角色卡，编辑器审阅后入库）及 ST 兼容卡导入（V1 平铺/V2/V3/Pygmalion JSON，scenario 丢弃，导入后进编辑器审阅）。独立入口 `streamlit run trpg_app.py`。

技术栈：Python 3.10+、DeepSeek API（`openai` SDK）、Streamlit、Pydantic、python-docx、duckduckgo-search、python-dotenv。

---

## 环境与配置

- 依赖清单：`requirements.txt`（11 项：`openai>=1.0`、`python-dotenv`、`pydantic`、`streamlit>=1.30`、`python-docx`、`ddgs`、`fastapi>=0.110`、`uvicorn>=0.29`、`httpx`、`python-multipart`、`langgraph>=0.2`）。
- 仓库根目录有 `.venv/`（Python 3.15.2，由 `python -m venv .venv` 创建，已安装 `requirements.txt` 全部依赖含 `fastapi`、`uvicorn`、`httpx`、`python-multipart`、`langgraph`、`streamlit`）。系统 Python 未安装完整依赖——运行测试或服务必须使用 `.venv/Scripts/python.exe`。
- Node.js / npm 在沙箱中可能报 Access denied，构建前端需在必要时使用非沙箱模式执行。
- API 配置：复制 `.env.example` 为 `.env`，支持变量 `LLM_MODEL_ID` / `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_TIMEOUT`。离线演示与测试支持 `DMKP_FAKE_LLM=1` 与 `DMKP_DATA_DIR`。
- `.env` 含真实密钥，**绝不提交、不读取外泄**；Web 设置页仅做内存级临时覆盖，永不写盘或回显明文。
- Streamlit 主题基底：`.streamlit/config.toml`（dark 基底 + 红色 `#FC3D21` primaryColor + 等宽字体，NASA 朋克风）。
- 运行时会写 `outputs/`（生成结果、记忆 JSON）与 `data/styles/`（风格 skill JSON，已有 `刘慈欣.json`、`我自己.json`、`苍蓝星.json` 三份示例产物）。

## 构建与运行命令

```bash
.venv/Scripts/python.exe -m pip install -r requirements.txt   # 安装 Python 依赖
.venv/Scripts/python.exe -m server                            # 启动 FastAPI 后端（127.0.0.1:8765，托管 web/dist）
cd web && npm install && npm run build                        # 构建 React/TS 前端 SPA（产出 web/dist）
cd web && npm run dev                                         # 前端热更新开发（代理 /api -> 127.0.0.1:8765）
streamlit run app.py                                          # 保留的原写作助理 Streamlit GUI
streamlit run trpg_app.py                                     # 保留的原 TRPG Streamlit GUI
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe tests/test_basic.py        # 86 个基础回归测试（含 BUG-001 Python 3.12 急切注解 AST 审计、耦合反派时钟、Takens 状态轨迹、相变节拍器与推演集成）
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe tests/test_trpg_engine.py  # 54 个 TRPG 引擎/规则/软硬门禁/防幻觉/18项专项回归/反派时钟/Takens 轨迹/相变节拍器/动态检索/角色导入测试
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe tests/test_server.py       # 15 个 FastAPI/SSE/检视器/资产/时钟/终端/记忆隔离/反派时钟/Takens 轨迹/相变节拍器/预埋Wiki/统一角色库集成测试
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe tests/test_studio_api.py   # 13 个 Studio API 测试（含反派时钟、耦合推演、实时状态轨迹与相变节拍器）
```

- 全部 4 个测试脚本均通过 `__main__` 直接运行（非 pytest），合计 **168 个测试用例**，全部无需 API Key 或外网。
- Windows 控制台默认 GBK 编码时，测试输出中的 emoji（✅🎉）会触发 `UnicodeEncodeError`——需 `PYTHONIOENCODING=utf-8` 运行。
- `启动跑团平台.bat` 为 Windows 一键启动脚本（自动构建缺失的 `web/dist` 并拉起 `python -m server`）。
- `probe_issue.py` 是一次性调试探针脚本（需要 API Key），非测试。
- `main.ipynb` 是 Jupyter 演示，非生产路径。
- 没有 linter / formatter / CI 配置——不要臆造。
- 无独立部署流程：本工具即本地运行的 Streamlit 应用，`streamlit run app.py` 就是全部。

## 目录结构与模块划分

```
app.py                      # Streamlit GUI 入口（单体 2037 行，NASA 朋克任务控制台布局）
main.ipynb                  # Jupyter 演示
probe_issue.py              # 临时调试探针（需 API Key）
requirements.txt            # 依赖
.env.example                # API 配置模板
.streamlit/config.toml      # Streamlit 暗色主题
src/ui/nasa_punk.py         # 表现层：全局 CSS + deck_header/module_label/telemetry_strip/status_chip（纯展示，无交互状态）
src/writing_assistant/      # 核心包（__init__.py 汇总导出全部公开符号）
├── llm_client.py           # DeepSeekClient：chat_completion / chat_completion_json / structured_output
├── models.py               # 全部 Pydantic 模型（Character(含goals)/WorldRule/Setting/Violation/ResearchBrief/PlotOutline/RedteamReport/ReferenceWork/WritingStyleSkill/EditorReview/CouncilReport/CoCreationTurn/StateChange/SceneBeat/SimulationResult 等）
├── knowledge_graph.py      # StoryKnowledgeGraph：角色/地点/事件/规则内存存储，to_dict/from_dict/clone 支持世界线分支
├── validators.py           # 4 个符号逻辑校验器 + ValidatorPipeline（信号词常量供 world_wiki_validators 复用）
├── world_wiki.py           # WorldWiki/WikiPage：维基百科式知识库，CRUD + to_knowledge_graph() + Markdown 可逆编辑 + 旧世界书迁移
├── world_wiki_validators.py# WorldWikiRuleValidator（关键词→LLM 批量确认）、SettingConsistencyValidator
├── world_wiki_agent.py     # WorldWikiAgent：多智能体摄入（规划/撰写/聚合）/对话维护/增量更新/体检（WikiUpdate/LintReport）
├── agents.py               # UnderstandingAgent/SettingFeedbackAgent/ImagePromptAgent(+ImagePromptTool)/ContinuationAgent/WritingOptimizer + 共享提取函数 + System Prompt 常量
├── collaborative_agents.py # ResearchAgent/PlotAgent/LanguageAgent/RedteamAgent + CollaborativeWritingPipeline
├── council_agents.py       # EditorCouncilAgent：多编辑并行审阅 + 主编聚合（CouncilReport 可缓存为改写指导）
├── cocreation_agent.py     # CoCreationSession：共创续写会话（轮次记录、用户编辑记录、上下文构建）
├── simulation_agent.py     # WorldSimulationAgent：束搜索世界推演 + apply_state_changes + 耦合反派时钟演化
├── adversary.py            # 共享耦合反派/势力时钟内核（AdversaryClock / CoupledMapAdversaryEngine / seed_adversary_clocks）
├── trajectory.py           # 共享 Takens 低维状态延迟轨迹内核（ObservableSnapshot / TrajectoryObserver / DeterministicTakensObserver）
├── pacer.py                # 共享相变节拍器测试特性内核（PhasePacerState / PhaseTransitionPacer / MonteiroBifurcationPacer / 全局开关）
├── reference_agent.py      # ReferenceAgent：同人模式参考作品检索/提炼/格式化
├── style_distiller.py      # DistillationAgent + SkillStore（二重身，持久化 data/styles/<author>.json）
├── memory.py               # DocumentMemory：文档/选中段落/设定/KG/世界wiki/参考作品/操作历史，JSON 序列化（exclude_wiki 支持 repo 场景）
├── work_store.py           # WorkStore：作品repo 持久层（注册表/作品 CRUD/wiki 目录落盘/快照节流滚动）
├── docx_io.py              # DocxIO：.docx 读写静态方法
├── search_tool.py          # WebSearchTool：DuckDuckGo 搜索，search_multiple 线程池并发（max_workers 上限 8）
src/trpg/                   # TRPG 并行系统包（__init__.py 汇总导出）
├── models.py               # CharacterCard(统一角色)/Persona/CharacterSheet/MemoryEntry(含可见性隔离)/TrackedAsset/GameClock/PersonalTerminalState/PrepMode/SessionState
├── assets.py               # 唯一编号资产台账（AST-0001 + 变更原因审计）与装备修正去重引擎（effect_key 取最高值）
├── world_clock.py          # 统一游戏时钟（推进日期、预约与长期工程进度）
├── terminal.py             # 个人终端仪表盘、待办 CRUD 与零剧透智能助理
├── pipeline/               # 可插拔架构管道（11 个 ABC：interfaces / input_classifier / retrievers / context_manager / validator / scheduler / adversary / trajectory / pacer）
├── graph.py                # LangGraph 跑团状态图（23 节点含 readjudicate_check、软/硬门禁与 OOC 修正穿透 + Mermaid 与组件清单导出）
├── characters.py           # CharacterLibrary 统一角色库、跨模块互转与多格式角色导入器（ST JSON/PNG、.st 骰娘串、MD、Wiki、锻造）
├── dice.py                 # 骰子引擎（1d4~1d100 + 奖惩骰/留高低/表达式求值）
├── rules/                  # 可插拔规则集（base.py / coc7.py / dnd5e.py / cpred.py / freeform.py / __init__.py）
├── cards.py                # CardStore：旧版角色卡库接口（与 CharacterLibrary 共用 data/trpg/cards/<名>.json）
├── card_smith.py           # 设定直出角色卡
├── prompts.py              # ST 式 prompt 骨架 + <<<STATE>>> 协议 + 摘要提示
├── dm_agent.py             # DMAgent：narrate / narrate_stream + split_dm_output + StreamMarkerFilter
├── character_agent.py      # CharacterAgent：单角色扮演 act / act_stream（含防串戏截断）
├── session.py              # TRPGSession：LangGraph 驱动 play() 事件流、检定挂起/自动结算、undo、滚动摘要、死亡跳过
├── modules.py              # 原创模组加载器（读取 data/modules/*.json）
├── preset_wikis.py         # 预埋基础世界观 Wiki 加载与合并（读取 data/preset_wikis/*.json）
├── fake_llm.py             # FakeLLMClient：离线模拟引擎（测试与 DMKP_FAKE_LLM=1）
└── store.py                # TRPGStore：会话持久化（session.json + messages.jsonl + wiki/ 目录）
server/                     # FastAPI 后端（python -m server，127.0.0.1:8765）
├── __main__.py             # uvicorn 启动入口
├── app.py                  # 应用装配、CORS、web/dist 静态托管与 SPA fallback
├── deps.py                 # DMKP_DATA_DIR/DMKP_FAKE_LLM/内存 LLM 配置/并发锁/状态脱敏
└── routers/                # system.py / rulesets.py / characters.py / cards.py / sessions.py / studio.py
web/                        # Vite + React 18 + TS SPA 前端（#FC3D21 深色跑团风）
└── src/                    # api/ components/ pages/ (含 studio/) store/ styles/
data/modules/               # 原创开团模组 JSON（纳入 git：coc7_fog_lighthouse / dnd5e_ember_crypt / cpred_neon_debt / cpred2049_101_v01）
data/preset_wikis/          # 预埋基础世界观 Wiki JSON（纳入 git：coc7_mythos / dnd5e_fantasy / cpred_neon / cpred_shenlong_2049）
docs/PLATFORM_SPEC.md       # Web 平台架构与 API 契约
启动跑团平台.bat            # Windows 一键启动脚本
trpg_app.py                 # TRPG Streamlit 入口（保留，与新引擎兼容）
data/examples/              # 示例文档（sample_setting.txt/.docx）
data/styles/                # 已蒸馏的写作风格 skill JSON（运行时产物）
outputs/                    # 生成结果与记忆文件输出目录（运行时产物）
tests/
├── test_basic.py           # 基础测试脚本（86 个测试函数，含 BUG-001 注解审计与耦合反派时钟内核，无 LLM 依赖）
├── test_trpg_engine.py     # TRPG 引擎/规则集/软硬门禁/防幻觉/18项专项回归/反派时钟/动态检索/调度/统一角色导入测试（54 个）
├── test_server.py          # FastAPI/SSE/并发锁/脱敏/检视器/资产/时钟/终端/记忆隔离/反派时钟/统一角色库集成测试（15 个）
└── test_studio_api.py      # 写作工坊 Studio API 测试（13 个）
```

依赖方向（自下而上）：`models`（零依赖）→ `llm_client` / `knowledge_graph` / `search_tool` / `docx_io` → `world_wiki` / `validators` → `world_wiki_validators` / `world_wiki_agent` / `agents` / `reference_agent` / `style_distiller` / `memory` → `collaborative_agents` / `council_agents` / `cocreation_agent` / `simulation_agent` → `__init__.py` → `app.py`。

## 关键架构与数据流

1. **结构化输出**：LLM 输出通过 prompt 注入 JSON Schema → `chat_completion_json()` 解析 → Pydantic 验证；不使用 API native `response_format`。`structured_output` 在 LLM/JSON 失败时抛 `RuntimeError`，逐字段剔除容错，绝不静默返回空模型。**错误通道**：`chat_completion` 失败抛 `LLMError`（RuntimeError 子类），错误绝不混入生成文本；GUI 各阶段统一 try/except 容错并复位状态机。
2. **理解对齐**：所有创作功能执行前先生成「理解概括」→ 用户审阅纠偏 → 纠偏文本作为 `understanding` 参数传入 Agent。文档哈希未变则复用理解。
2b. **主文本/设定文本双通道**（严格分流）：主文本（document_text，小说正文）供续写/优化/协作/共创/生图/推演/集群审议/二重身与 wiki📖按主文本更新（故事进展检测，source_doc 锚点）与⚙️按设定文本更新（canon 对齐经天意管线，source_setting 锚点）双通道按钮；设定文本（setting_text，DocumentMemory 字段，随作品持久化）供 wiki 自动总结、设定评价、天意干预（设定直出，预填设定甲板文本、执行时自动存回）。理解对齐按 action 分流（`get_understanding_source`：设定评价→设定文本，其余→主文本）；GUI 主区「02 设定甲板」为设定唯一编辑入口。
3. **Reflection 循环（ContinuationAgent）**：构建 KG → 生成初稿 → 从生成文本提取事件合并临时 KG → `ValidatorPipeline.validate()` → 有违规则修正，最多 `max_iterations` 轮。
4. **世界wiki增强校验**：`ValidatorPipeline` 构造时注入 `world_wiki` 会自动追加 `WorldWikiRuleValidator` + `SettingConsistencyValidator`；规则仅取自 wiki「规则」类页面。
5. **上下文注入顺序**：reference（同人设定）→ style（二重身风格）→ understanding → 正文。`reference`/`style` 只作上下文，**不参与符号校验**。
6. **世界推演（WorldSimulationAgent）**：`build_knowledge_graph()` 构建初始 KG（复用 agents.py 共享函数）→ 每步对每条世界线单次 LLM 调用提议 branching 个候选节拍（SceneBeat：Event + StateChange 状态补丁 + 戏剧性自评分）→ 候选并入临时 KG 经 ValidatorPipeline 校验，新增「严重」违规即剪枝（全灭时回退保留违规最少 1 条防死锁）→ 按评分束剪枝保留 top-beam 世界线 → `apply_state_changes()` 确定性写回状态。终选累计分最高世界线，`SimulationResult.to_context()` 经 `PlotAgent.run(simulation=...)` 注入为情节骨架参考。KG 世界线分支依赖 `StoryKnowledgeGraph.clone()`（to_dict/from_dict 深拷贝）。
7. **作品repo 持久化**：`bootstrap_work()` 启动自举（注册表 active → 加载；无则以当前会话创建默认作品）；运行期间以 session 内存为事实来源，脚本尾部 `autosave_if_dirty()` 按 `updated_at + wiki.version` 脏检查落盘（document.txt + memory.json[exclude_wiki] + wiki/ 目录）；切换作品保存当前并重置全部派生状态；wiki/ 目录可在外部编辑器直接修改，启动/切换时以文件为准重建内存。
8. **GUI 状态机**（`app.py` 字符串状态）：`understanding_stage`（idle→reviewing→executing）、`collab_stage`（idle→research_review→plot_review→final_review，final_review 内可打回触发 Redteam 修改循环）、`world_wiki_stage`（idle→generating/editing/chatting/linting，editing 内含页面编辑/Markdown 浏览/Markdown 编辑三个 tab）、`reference_stage`（idle→retrieving/editing/extracting）、`style_stage`（idle→distilling/viewing）、`cocreation_stage`（idle→active，chatbot 共创页面）。世界推演由侧边栏 `sim_enabled` 开关控制（默认关），轨迹缓存于 `collab_simulation`。Session state key 30+ 个，初始化分散在多处。

## 代码风格与约定

- **代码、注释、文档、GUI 文案均为中文**；标识符用英文。docstring 用中文简述职责。
- 模块注释分节用 `# -------------------- 标题 --------------------` 风格（见 app.py）。
- Agent 类统一模式：构造函数注入 `client`（可选 `world_wiki`），`run()` 方法返回 Pydantic 模型或 str；`run()` 普遍带 `understanding=""` / `reference=""` / `style=""` 注入参数（已核实存在于 `agents.py` 与 `collaborative_agents.py` 的各 run 签名）——**新增 Agent 或修改 run() 签名时必须同步更新这些注入参数及 app.py 调用点**。
- `__init__.py` 汇总导出全部公开符号；新增模块/类需在此登记。
- 共享逻辑已提取到 `agents.py` 模块级函数（`extract_setting`/`extract_events`/`build_knowledge_graph`/`build_injection`），ContinuationAgent 与 CollaborativeWritingPipeline 共用——**不要复制粘贴这些提取逻辑**；上下文注入段统一经 `build_injection()`（reference→style→wiki→understanding），违规格式化统一经 `validators.format_violations()`，校验管道统一经 `make_validator_pipeline()` 工厂构造。
- `tools.py` 已合并入 `agents.py`（`ImagePromptTool` 定义于 `agents.py:144`，经 `__init__.py` 再导出）；不要再建 tools.py。注意 README 的项目结构图仍列着 `tools.py`，已过时，以本文件为准。
- 校验信号词（`FORBIDDEN_SIGNALS`/`RESTRICTED_SIGNALS`/`extract_rule_keywords`）统一定义在 `validators.py`，`world_wiki_validators` 复用，避免重复定义。
- 表现层（`src/ui/nasa_punk.py`）只做纯展示，widget key 与交互逻辑留在 app.py。
- `word_count` 用非空白字符数（中文友好），不是 `split()`。

## 测试说明

- 唯一测试：`tests/test_basic.py`，79 个测试函数，覆盖模块导入、KG+校验器违规检出、.docx 读写与分段对称、DocumentMemory CRUD/序列化/KG 事件恢复/设定文本通道、Agent 参数签名（用 `inspect` 检查 understanding/reference/style/temperature 参数存在）、世界wiki全流程（CRUD/KG 编译/Markdown 可逆编辑/wiki 目录序列化/旧数据迁移/mock refine/增量更新检测/多智能体摄入容错与回退/天意归并与概况携带/wiki 互通/校验器集成）、作品repo（WorkStore 注册表/CRUD/wiki 目录落盘/快照节流与滚动/多作品隔离）、TRPG（骰子/调度/补丁/回合流/prompt/持久化/角色卡锻造/ST 兼容导入/开团种子 wiki）、风格 skill、结构化输出容错、LLMError 错误通道、Reflection 过期违规/死亡误报/KG 深拷贝等回归、JSON 控制字符容错、搜索后端降级链、ReferenceAgent 空结果抛错、Redteam 模型与红队方法签名、集群审议、共创续写会话、世界推演（goals 字段/KG clone/状态补丁/剪枝与回退，mock client）。
- **全部测试不依赖 LLM / API Key / 网络**；新增功能应沿用此模式（签名检查、纯数据构造、mock 掉 search/LLM）。
- 运行方式：`.venv/Scripts/python.exe tests/test_basic.py`（配 `PYTHONIOENCODING=utf-8`），已实测全部通过。
- 改 Agent 的 `run()` 签名时同步更新对应 `test_*_param_signature` 测试。

## 安全注意事项

- API Key 从 `.env`（`LLM_API_KEY`）读取，GUI 侧边栏可覆盖；`get_client()`（`app.py:55`）用 `@st.cache_resource` 缓存——Key 不写入任何输出文件。
- `.env` 在 `.gitignore` 中；`outputs/`、`data/styles/`、`data/works/` 是运行时产物。
- DuckDuckGo 搜索免费无需 Key，但 `search_tool` 搜索异常时返回 title="搜索异常" 的特殊条目而非抛异常——调用方需检查。
- `DocumentMemory.replace_selection` 用 `str.replace(..., 1)` 仅替换首次匹配，选中段落重复出现时会误匹配——修改时注意。
- LLM prompt 会注入用户文档全文与 wiki 内容，注意 token 消耗；`world_wiki_agent.refine()` 只送目录+相关页，但 `lint()` 与 `generate()` 仍是整本/全文进 prompt 的 token 热点。

## 已知技术债（改代码前先读 CLAUDE.md）

`CLAUDE.md` 是更详细的模块速查与重构记录（2026-07-16 重构：文件合并、去硬编码、去重复、性能优化）。其中列出的「可精简点」多为已知待办，例如：`app.py` 单体文件可拆分、session state 初始化分散、`history` 无大小限制等。修复这些之前注意 CLAUDE.md 中标注的「已解决项」不要重复处理。

## 跑团引擎增量开发约定

涉及 `src/trpg`、会话 API 或存档时，先看 [架构](../ARCHITECTURE.md) 和 [数据权威表](../DATA_MODEL.md)。术语、流程和交付检查见 [开发准则](../DEVELOPMENT.md)。上面的测试数量是历史快照，新增回归用 `python tests/test_world_authority.py`。

- 先定位现有写入者，再扩展功能。分别检查 DM 输出解析、校验、提交、读回及模型实际看到的上下文。仅在模型类上添加字段不能证明功能已接通。
- 使用已有资产、角色表、时钟和项目接口。不要在 variables 下复制一份相同状态。保留旧存档中无法安全识别的文本，不按模糊名称批量改写。
- 明确新功能依赖游戏分钟、特定事件还是叙事回合；同一事件重试时不能重复扣款、发物品或推进时间。用户只读询问不触发世界写入。
- 对拒绝写入、旧档和权限边界补充测试。报告测试环境和实际覆盖范围。没有运行完整图时明确标注。
