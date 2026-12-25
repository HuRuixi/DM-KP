> 历史快照，仅用于查阅旧项目背景及写作模块历史。命令、测试数量、接口与待办均可能过期。当前开发约定见 [AGENTS.md](../../AGENTS.md)。

# CLAUDE.md — 写作助理 Agent & DM-KP 跑团平台速查

> 供 Claude 代码审阅、重构精简时快速定位。每个模块列出职责、公开 API、依赖关系与可精简点。

---

## Web 单人跑团平台转型（2026-12-21 新增）

- 完整契约见 `docs/PLATFORM_SPEC.md`。
- `src/writing_assistant/llm_client.py` 仅新增 `chat_completion_stream()`；其余写作助理核心保持向后兼容。
- `src/trpg/` 升级为支持可插拔规则集（`rules/{coc7,dnd5e,freeform}`）、`<<<STATE>>>` 单次可流式 DM 协议（`StreamMarkerFilter` 防泄露）、`TRPGSession.play()` 事件流、检定挂起/续演、撤销快照、滚动摘要、原创模组（`data/modules/`）及离线 `FakeLLMClient`。
- 新增 FastAPI 后端 `server/`（SSE `/api/sessions/{id}/turn` + 并发锁 + 私密字段剥离 + `/api/studio/*` 工坊路由）与 React/TS SPA 前端 `web/`（深色桌面风 `#FC3D21`）。
- 全部测试（126 个）均无需 API Key 或外网。三智能体协作流水线、共创续写、世界推演暂未合入 Studio v1。

---

## 重构变更记录（2026-07-16）

**文件合并与删除**
- `tools.py` 合并入 `agents.py`（`ImagePromptTool` 现定义于 agents.py，`__init__.py` 仍导出）
- 删除死代码 `MemoryAwareAgent`（未被任何模块使用）
- 删除 `knowledge_graph.relations` 三元组及 `add_relation`（从未被校验器消费）

**Bug 修复**
- 修复 `WorldBookRuleValidator` 中 `_` 未定义的 NameError（原被上层 try/except 静默吞掉，导致该校验器有规则时实际不工作）

**去硬编码**
- `WorldRuleValidator` 通用化：基于 `kg.rules` + 禁止信号词 + n-gram 重叠匹配，去掉"雾隐城/天轨"硬编码
- `AbilityConsistencyValidator` 去掉"人类+雾力"硬编码分支
- 信号词 `FORBIDDEN_SIGNALS`/`RESTRICTED_SIGNALS` 与 `extract_rule_keywords` 统一至 `validators.py`，`world_book_validators` 复用

**去重复**
- 提取共享模块函数 `extract_setting`/`extract_events`/`build_knowledge_graph`（agents.py），`ContinuationAgent` 与 `CollaborativeWritingPipeline` 共用
- `llm_client` 提取 `_strip_code_fence`，简化 `structured_output` 容错
- `WorldBook` CRUD 内部泛型化（`_add_unique`/`_replace_item`/`_remove_item`）

**性能与质量优化**
- `word_count` 改为非空白字符数（中文友好）
- `search_multiple` 改为线程池并发
- `world_book_agent.generate` 合并 2 次 LLM 调用为 1 次（`_WorldBookDraft` 中间结构）
- `WorldBookRuleValidator` 改为批量 LLM 确认（`_batch_confirm`）

**GUI 辅助**
- `app.py` 提取 `reset_results`/`reset_understanding_state`/`reset_collab_state`，消除 session_state 重置重复

> 下方各模块速查中标注的"可精简点"，凡上述已解决的不再单独标注。

---

## 同人模式（2026-07-16 新增）

允许用户为创作指定参考作品（原著），其设定作为**上下文**注入各创作 Agent（与 `understanding` 同模式，不参与符号校验）。

**数据模型：** `models.ReferenceWork`（title/author/genre/summary/characters/world_rules/tone/sources），复用 `Character`/`WorldRule`。

**获取方式（`reference_agent.ReferenceAgent`）：**
- `retrieve(work_title, hint)` - 联网检索（`WebSearchTool` 并发）+ LLM 提炼
- `extract(text)` - 从用户粘贴的文本提炼
- `to_context(reference)` (静态) - 格式化为可注入的紧凑文本

**注入点：** `SettingFeedbackAgent`/`ImagePromptAgent`/`ContinuationAgent`/`WritingOptimizer`/`PlotAgent`/`LanguageAgent` 的 `run()` 及 `CollaborativeWritingPipeline.run`/`run_from_plot` 均新增 `reference: str = ""` 参数。

**存储：** `DocumentMemory.reference_work`（独立持久化，文档变化不清空）。

**GUI：** 侧边栏「同人模式」开关；启用后可智能检索/手动编辑/从文本提炼；`app.py` 各功能执行时经 `get_reference_context()` 注入。

---

## 二重身（2026-07-16 新增）

将写作风格蒸馏为可复用的 skill，按作者独立持久化到 `data/styles/`，全局选中一个激活并注入各创作 Agent（与同人模式同模式，但注入"写作风格"而非"原著设定"）。

**数据模型：** `models.WritingStyleSkill`（author/style_summary/language_traits/narrative_prefs/sentence_rhythm/tone/vocabulary/exemplar_snippets/source_note）。

**核心组件（`style_distiller.py`）：**
- `DistillationAgent.distill(document_text, author, source_note)` - LLM 结构化提炼写作风格
- `DistillationAgent.to_context(skill)` (静态) - 格式化为可注入的紧凑文本
- `SkillStore` - 管理 `data/styles/<author>.json` 文件 CRUD（`list_authors`/`load`/`save` 覆盖/`delete`，文件名安全化）

**注入点：** 与同人模式相同的 `run()` 均新增 `style: str = ""` 参数（`SettingFeedbackAgent`/`ImagePromptAgent`/`ContinuationAgent`/`WritingOptimizer`/`PlotAgent`/`LanguageAgent` + `CollaborativeWritingPipeline.run`/`run_from_plot`）。注入顺序：reference -> style -> understanding -> 正文。

**存储：** 独立于 `DocumentMemory`，按作者持久化到磁盘，跨会话/文档复用；同作者重新蒸馏覆盖更新。

**GUI：** 侧边栏「👥 二重身」selectbox 选激活风格 + `🥃 蒸馏`/`📋 查看`/`🗑️ 删除`；蒸馏时输入作者名 + 选文档来源（当前文档/选中段落）；`app.py` 各功能执行时经 `get_style_context()` 注入。

---

## 项目概览

基于 DeepSeek API 的写作辅助工具，Streamlit Web GUI，核心能力：

| 能力 | 说明 |
|------|------|
| .docx 编辑器 | 上传/编辑/下载 Word 文档 |
| 设定评价 | 对整篇文档做专业评审 |
| 文生图提示词 | 生成 Midjourney/GPT-Image 提示词 |
| 写作优化 | 优化选中段落 + 一键替换原文 |
| 自动续写 | 从文档末尾续写 + 符号逻辑校验 |
| 三智能体协作 | Research → Plot → Language → 用户审阅（打回则 Redteam 挑刺 → Language 修改 → 再审）流水线 |
| 世界书 | 结构化知识基础，可自动生成/手动编辑/对话完善 |
| 同人模式 | 参考原著设定，智能检索/手动编辑/文本提炼，注入各创作功能 |
| 二重身 | 蒸馏写作风格为 skill，按作者持久化，全局激活注入各创作功能 |
| 上下文记忆 | 导出/导入 JSON 记忆文件 |

**技术栈：** Python 3.10+, DeepSeek API (OpenAI 兼容), Streamlit, Pydantic, python-docx, DuckDuckGo Search

---

## 模块速查

### 1. `llm_client.py` — LLM 客户端

**职责：** DeepSeek/OpenAI 兼容 API 封装，三层调用接口。

**公开 API：**
| 方法 | 返回 | 用途 |
|------|------|------|
| `DeepSeekClient(model_id, base_url, api_key, timeout)` | — | 构造函数，从 `.env` 读默认值 |
| `.chat_completion(messages, temp, max_tokens, response_format)` | `str` | 原始文本补全 |
| `.chat_completion_json(messages, temp, max_tokens)` | `dict` | 强制 JSON 输出（system prompt 约束） |
| `.structured_output(messages, model_class, temp, max_tokens)` | `PydanticModel` | 输出解析为目标 Pydantic 模型 |

**依赖：** `openai`, `python-dotenv`, `pydantic`

**内部细节：**
- `chat_completion_json` 会在消息末尾追加 "只输出 JSON" 的 system prompt，并做 markdown 代码块清理
- `structured_output` 通过 `model_json_schema()` 注入 schema 到 prompt，不是 native structured output
- `chat_completion` 失败时返回占位文本；`structured_output` 在 LLM/JSON 失败时抛 `RuntimeError`，个别字段校验失败时逐字段剔除容错，绝不静默返回空模型

**可精简点：**
- `chat_completion_json` 和 `structured_output` 有重复的 JSON 清理逻辑
- native structured output（`response_format`）可用但未使用，当前仅用 prompt 注入 schema

---

### 2. `models.py` — Pydantic 数据模型

**职责：** 所有结构化数据的 Schema 定义，用于 LLM 输出解析与内部传递。

**模型清单（15 个）：**

| 模型 | 字段 | 用途 |
|------|------|------|
| `Character` | name, aliases, species, status, abilities, affiliations, description | 角色 |
| `WorldRule` | description, scope, exceptions | 世界观规则 |
| `Location` | name, description, properties | 地点 |
| `Event` | description, chapter, time, location, participants, effects | 事件 |
| `Setting` | title, genre, summary, world_rules, characters, locations, plot_outline | 聚合设定 |
| `Violation` | type, description, severity, suggestion, related_entities | 校验违规 |
| `ImagePrompt` | prompt, negative_prompt, target_model, aspect_ratio, style_notes | 文生图提示词 |
| `ContinuationResult` | text, violations, iterations, is_valid | 续写/优化结果 |
| `ResearchBrief` | topic, search_queries, facts, real_world_prototypes, sources | 调研简报 |
| `PlotOutline` | plot_direction, style_notes, scene_beats, characters_involved | 情节纲要 |
| `RedteamIssue` | aspect, description, suggestion | 红队挑出的单个问题 |
| `RedteamReport` | issues, revision_plan, user_feedback | 红队审稿报告 |
| `CollaborativeWritingResult` | research_brief, plot_outline, draft_text, violations, iterations, is_valid, user_background, user_plot_guidance, redteam_report, revision_count | 协作结果 |
| `ReferenceWork` | title, author, genre, summary, characters, world_rules, tone, sources | 同人参考作品 |
| `WritingStyleSkill` | author, style_summary, language_traits, narrative_prefs, sentence_rhythm, tone, vocabulary, exemplar_snippets, source_note | 二重身风格 skill |

**依赖：** `pydantic`

**可精简点：**
- `ContinuationResult` 和 `CollaborativeWritingResult` 共享 violations/iterations/is_valid 模式，可提取基类
- `Setting.plot_outline` 是 `List[str]`，而 `PlotOutline` 是独立模型——两处表示剧情的数据结构不一致

---

### 3. `knowledge_graph.py` — 知识图谱

**职责：** 维护角色、地点、事件、规则及关系三元组的内存存储，为校验器提供结构化数据。

**公开 API：**
| 方法 | 说明 |
|------|------|
| `StoryKnowledgeGraph()` | 构造空图谱 |
| `.add_character(c)` / `.add_location(l)` / `.add_event(e)` / `.add_rule(r)` | 添加实体（同名合并） |
| `.add_relation(subject, predicate, object_)` | 添加三元组 |
| `.get_character(name)` | 按名称/别名查找 |
| `.get_location(name)` | 按名称查找 |
| `.find_events_for(entity_name)` | 查找涉及某实体的所有事件 |
| `.find_events_with_effect(keyword)` | 按 effect 关键词查找事件 |
| `.merge(other_kg)` | 合并另一个 KG |
| `.from_setting(setting)` | 从 Setting 对象构建 KG |
| `.to_dict()` | 序列化为 dict |

**内部存储：**
```python
characters: Dict[str, Character]
locations: Dict[str, Location]
events: List[Event]
rules: List[WorldRule]
relations: List[Tuple[str, str, str]]
```

**依赖：** `.models`

**可精简点：**
- `relations` 三元组字段被添加但从未被任何校验器消费——可考虑删除或实现关系校验
- `find_events_with_effect` 和 `find_events_for` 未被外部调用（仅在 validators 中间接使用）

---

### 4. `validators.py` — 符号逻辑校验器

**职责：** 基于 KG 执行轻量级规则检查，4 个内置校验器 + 1 个管道。

**校验器清单：**

| 校验器 | 检查内容 | 严重度 |
|--------|---------|--------|
| `CharacterConsistencyValidator` | 死亡角色后续出场 | 严重 |
| `AbilityConsistencyValidator` | 角色使用未声明能力；人类操控雾气 | 严重/中等 |
| `WorldRuleValidator` | 事件违反世界规则（硬编码雾隐城规则） | 严重/轻微 |
| `TimelineValidator` | 同一角色同时间多地点 | 中等 |

**`ValidatorPipeline`：**
- 构造函数可注入 `world_book`，自动追加 `WorldBookRuleValidator` + `SettingConsistencyValidator`
- `validate(kg)` 依次执行所有校验器，每个异常被捕获为 Violation

**依赖：** `.knowledge_graph`, `.models`, 可选 `.world_book_validators`

**可精简点：**
- `WorldRuleValidator` 硬编码了「雾隐城」「天轨」等示例世界的关键词——应完全由 WorldBook 规则驱动
- `AbilityConsistencyValidator` 中「人类 + 雾力 = 违规」是硬编码逻辑，与 WorldBook 规则机制重复
- `AbilityConsistencyValidator` 的正则 `{kw}(.{{2,20}}?)(?:能力|之力|术|技能|力量)` 对中文能力抽取的覆盖率有限
- `TimelineValidator` 只检查「同一 time 字段」，对未标时间的事件无校验

---

### 5. `world_book.py` — 世界书

**职责：** 用户可编辑的结构化知识基础（Pydantic 模型），比松散 KG 更权威持久。

**公开 API：**
| 方法 | 说明 |
|------|------|
| `WorldBook(setting, custom_rules, version)` | 构造 |
| `.to_dict()` / `.from_dict(data)` | 序列化/反序列化 |
| `.to_knowledge_graph()` | 转为 KG（合并 world_rules + custom_rules） |
| `.merge_setting(new_setting)` | 增量合入新设定（同名角色合并，规则去重） |
| `.add_rule(r)` / `.update_rule(i, r)` / `.remove_rule(i)` | 自定义规则 CRUD |
| `.add_character(c)` / `.update_character(i, c)` / `.remove_character(i)` | 角色 CRUD |
| `.add_location(l)` / `.update_location(i, l)` / `.remove_location(i)` | 地点 CRUD |
| `.stats()` | 返回 `{rules, characters, locations, version}` |

**字段：** `setting: Setting`, `custom_rules: List[WorldRule]`, `version: int`

**依赖：** `pydantic`, `.knowledge_graph`, `.models`

**可精简点：**
- 角色/地点/规则的 CRUD 方法结构几乎一致，可抽取泛型基类或使用泛型方法
- `merge_setting` 与 `StoryKnowledgeGraph.add_character/add_location` 的合并逻辑有重复（同名角色合并 aliases 等）

---

### 6. `world_book_validators.py` — 世界书校验器

**职责：** 基于 WorldBook 规则进行语义校验（比 validators.py 的硬编码规则更通用）。

**校验器清单：**

| 校验器 | 策略 |
|--------|------|
| `WorldBookRuleValidator` | 两层：关键词匹配（禁止/限制信号词）→ LLM 确认 |
| `SettingConsistencyValidator` | 检查事件参与者/地点是否在世界书中定义 |

**关键词提取逻辑（`_extract_keywords`）：**
- 从规则描述中取 `禁止/不可/无法/不能/不允许/严禁/不可设/绝不会` 之后的文本作为匹配关键词
- 也从 `必须/需要/应当/应/限定/限制` 提取（但仅用于匹配，不报违规）

**依赖：** `.knowledge_graph`, `.llm_client`, `.models`, `.validators`, `.world_book`

**可精简点：**
- `_extract_keywords` 的基于信号词的提取比较粗糙，复杂规则可能提取不到关键词 → 降级到「全文包含检查」分支（`len(rule.description) < 15`）
- `_llm_confirm_violation` 每次匹配都调一次 LLM，无缓存/批处理，有性能隐患

---

### 7. `world_book_agent.py` — 世界书 Agent

**职责：** 从文档自动生成世界书、多轮对话完善、导出 Markdown。

**公开 API：**
| 方法 | 说明 |
|------|------|
| `WorldBookAgent(client)` | 构造函数 |
| `.generate(document_text, understanding)` | 从文档自动提取 Setting + 自定义规则 → WorldBook |
| `.refine(world_book, user_instruction)` | 基于自然语言指令更新世界书 |
| `.to_markdown(world_book)` | 导出可读 Markdown |

**依赖：** `.llm_client`, `.models`, `.world_book`

**可精简点：**
- `generate()` 和 `_extract_custom_rules()` 各自调一次 LLM（共 2 次），可合并为单次调用
- `refine()` 把整个 world_book JSON 放进 prompt 让 LLM 修改——token 消耗大且小改动也可能丢失信息

---

### 8. `agents.py` — 写作 Agent

**职责：** 4 个 Agent 类 + `ImagePromptTool`，覆盖设定评价、生图、续写（带 Reflection）、优化、理解对齐。

**Agent 清单：**

| Agent | run() 签名 | 核心行为 |
|-------|-----------|---------|
| `UnderstandingAgent` | `run(text) → str` | 读文本 → Markdown 理解概括 |
| `SettingFeedbackAgent` | `run(setting_text, understanding) → str` | 基于理解对设定做专业评审 |
| `ImagePromptAgent` | `run(setting_text, image_type, target_model, count, understanding) → List[ImagePrompt]` | 委托 `ImagePromptTool` |
| `ContinuationAgent` | `run(context, task, system_prompt, understanding) → ContinuationResult` | 构建 KG → 生成 → Reflection 循环修正 |
| `WritingOptimizer(ContinuationAgent)` | `run(selected_text, document_context, understanding) → ContinuationResult` | 继承续写，拼接文档上下文后优化 |

**Reflection 循环（ContinuationAgent）：**
1. `_build_knowledge_graph(context)` — 提取 Setting+Events 构建 KG（若有 WorldBook 则以此为基底）
2. `_generate_text(...)` — 生成初稿
3. `_reflect(kg, text)` — 从生成文本提取事件 → 合并到临时 KG → 运行校验器
4. 若有 violation 且未达 max_iterations → `REFINEMENT_SYSTEM_PROMPT` 修正 → 回到步骤 3

**Prompt 常量（7 个）：** `FEEDBACK_`, `CONTINUATION_`, `OPTIMIZATION_`, `REFLECTION_`, `REFINEMENT_`, `UNDERSTANDING_SYSTEM_PROMPT`

**依赖：** `.knowledge_graph`, `.llm_client`, `.models`, `.validators`

**可精简点：**
- `_extract_setting` 逻辑在 `ContinuationAgent` 和 `CollaborativeWritingPipeline` 中完全重复 → 提取为共享函数
- `_extract_events` 同上
- `_reflect` 中从生成文本提取事件再合并 KG 的开销大，且 `ValidatorPipeline` 已在校验失败时捕获异常——双重容错
- 7 个 System Prompt 字符串散落在模块顶部，可考虑集中管理
- `MemoryAwareAgent` 只有一个静态方法，可考虑合并到 `DocumentMemory` 中

---

### 9. `collaborative_agents.py` — 三智能体协作

**职责：** ResearchAgent（联网调研） → PlotAgent（情节编排） → LanguageAgent（语言润色） → 用户审阅；被打回时 RedteamAgent（挑刺） → LanguageAgent（按意见修改） → 再次送审。

**Agent 清单：**

| Agent | run() 签名 | 核心行为 |
|-------|-----------|---------|
| `ResearchAgent` | `run(context, user_queries) → ResearchBrief` | DuckDuckGo 搜索 → LLM 提炼知识简报 |
| `PlotAgent` | `run(context, research_brief, user_background) → PlotOutline` | 基于调研 + 用户补充 → 情节纲要 |
| `LanguageAgent` | `run(context, research_brief, plot_outline, user_plot_guidance) → str` | 基于纲要 → 成文段落 |
| `LanguageAgent` | `revise(context, draft, redteam_report, user_feedback) → str` | 按红队审稿意见修改成文 |
| `RedteamAgent` | `run(context, draft, user_feedback) → RedteamReport` | 结合用户打回意见挑刺，输出审稿报告 |

**`CollaborativeWritingPipeline`：**

| 方法 | 说明 |
|------|------|
| `run_research(context, user_queries) → ResearchBrief` | 阶段 1 |
| `run_plot(context, research_brief, user_background) → PlotOutline` | 阶段 2 |
| `run_language(context, research_brief, plot_outline, user_plot_guidance) → str` | 阶段 3 |
| `run_redteam(context, draft, user_feedback) → RedteamReport` | 阶段 4a：打回挑刺 |
| `run_revise(context, draft, redteam_report, user_feedback) → (str, violations)` | 阶段 4b：按意见修改 + 校验修正 |
| `run_from_plot(context, research_brief, plot_outline, user_plot_guidance) → CollaborativeWritingResult` | 从已有纲要直接执行语言+校验 |
| `run(context, user_queries, understanding, user_background, user_plot_guidance) → CollaborativeWritingResult` | 全流程 |

**校验修正：** `_validate_draft` 构建 KG → `validator.validate()` → `_refine_if_violations` 修正一轮

**依赖：** `.knowledge_graph`, `.llm_client`, `.models`, `.search_tool`, `.validators`

**可精简点：**
- `_extract_setting` 与 `agents.py` 中的实现完全重复
- `_validate_draft` 中提取事件的代码与 `ContinuationAgent._extract_events` 重复
- `_refine_if_violations` 与 `ContinuationAgent` 的 Reflection 修正逻辑高度相似
- `run()` 和 `run_from_plot()` 共享大部分校验/修正逻辑，可统一
- `ResearchAgent._extract_queries` 用 LLM 提取搜索词——对于简单场景，可用关键词提取替代以节省 API 调用

---

### 10. `tools.py`（已合并入 `agents.py`）

`ImagePromptTool` 现定义于 `agents.py`，`ImagePromptAgent` 直接使用。原 tools.py 已删除。`__init__.py` 仍导出 `ImagePromptTool`（从 agents 再导出）以保持公开 API。

支持的 image_type：概念图、角色、场景、氛围板；target_model：midjourney、gpt-image。

### 11. `memory.py` — 上下文记忆

**职责：** 文档/选中段落/设定/KG/操作历史的容器，支持 JSON 序列化跨会话恢复。

**公开 API：**
| 方法 | 说明 |
|------|------|
| `DocumentMemory(...)` | 构造函数，所有参数可选 |
| `.update_document(text, filename)` | 更新文档（清空 setting/KG/understanding） |
| `.update_selected(text)` | 更新选中段落 |
| `.update_setting(setting)` | 更新设定 + 重建 KG |
| `.update_knowledge_graph(kg)` | 直接替换 KG |
| `.record(action, input_summary, output_summary, details)` | 记录操作历史 |
| `.get_context_for_continuation(max_chars)` | 取文档末尾上下文用于续写 |
| `.replace_selection(new_text)` | 替换选中段落（仅首次匹配） |
| `.append_text(text)` | 追加到文档末尾 |
| `.word_count()` / `.paragraph_count()` | 统计 |
| `.to_dict()` / `.from_dict(data)` | 序列化/反序列化 |
| `.save(path)` / `.load(path)` | 保存/加载 JSON 文件 |

**关键行为：**
- `update_document` 会清空 `extracted_setting`、`knowledge_graph`、`understanding`——强制下次重新抽取
- `replace_selection` 用 `str.replace(text, new_text, 1)` 做简单替换——若选中文本在文档中出现多次，仅替换首次匹配
- `get_context_for_continuation` 从截断位置向后找到最近换行符作为起始，避免半句截断

**依赖：** `.knowledge_graph`, `.models`

**可精简点：**
- `replace_selection` 的简单字符串替换容易误匹配——应用位置标记
- `word_count` 使用 `split()` 对中文不准确（中文无空格分隔）
- `history` 无大小限制，长期使用会无限增长

---

### 12. `docx_io.py` — .docx 读写

**职责：** 纯静态方法的 .docx 文件 I/O。

**公开 API：**
| 方法 | 说明 |
|------|------|
| `DocxIO.read_docx(source)` | 读 .docx → 纯文本（路径/bytes/BytesIO） |
| `DocxIO.write_docx(text, output_path)` | 写文本 → .docx 文件 |
| `DocxIO.to_bytes(text)` | 文本 → .docx 字节流（供 Streamlit 下载） |
| `DocxIO.paragraphs(text)` | 按空行切分段落 |

**依赖：** `python-docx`

**可精简点：**
- `write_docx` 和 `to_bytes` 中写段落的逻辑重复 → 提取 `_build_document(text)` 私有方法

---

### 13. `search_tool.py` — 联网搜索

**职责：** DuckDuckGo 免费搜索封装。

**公开 API：**
| 方法 | 说明 |
|------|------|
| `WebSearchTool(max_results).search(query)` | 单查询 → `List[{title, body, href}]` |
| `.search_multiple(queries)` | 多查询并行 → `{query: results}` |
| `.format_results(results)` | 格式化结果为可读文本（编号+标题+摘要+链接） |

**依赖：** `duckduckgo-search`

**可精简点：**
- `search_multiple` 是顺序调用而非并发，多条查询时延迟累加
- 搜索异常时返回特殊条目（title="搜索异常"）而非抛异常——调用方需检查

---

### 14. `app.py` — Streamlit GUI（入口）

**职责：** Streamlit Web 界面，单体 GUI 文件，NASA 朋克任务控制台风格。

**页面结构：**
```
侧边栏（module_label 模块标签）：
├── SYS // 全局配置（模型选择、温度、API Key）
├── DOC // 文档操作（上传 .docx、加载示例、清空）
├── MEM // 上下文记忆（保存/加载/清空 JSON）
├── SEL // 选中段落（手动复制文段）
├── LIB // 世界书（自动总结/编辑/对话完善/导出 Markdown）
├── REF // 同人模式（智能检索/手动编辑/从文本提炼/清空）
├── DOP // 二重身（激活风格/蒸馏/查看/删除）
└── OPS // 操作（设定评价/生图/优化/续写/协作续写/协作改写）

主区域：
├── 任务头部（masthead + telemetry_strip 遥测条：模型/链路/世界书/同人/风格）
├── 01 // 文档甲板（文档指标 + text_area + 下载 .docx）
├── 各工作流面板（理解对齐审阅 → 协作阶段 → 世界书/同人/二重身 stage）
├── 02 // 结果甲板（评价/生图/优化/续写/协作结果，有结果时才显示区段头）
└── 03 // 任务日志（操作历史）
```

**表现层：** `src/ui/nasa_punk.py`（`inject_theme()` 全局 CSS + `deck_header`/`module_label`/`telemetry_strip`/`status_chip` 纯展示组件）+ `.streamlit/config.toml` 暗色基底；widget key 与交互逻辑不经过表现层。

**状态机：**
- `understanding_stage`: `idle` → `reviewing` → `executing` → `idle`
- `collab_stage`: `idle` → `research_review` → `plot_review` → `final_review`（打回则 Redteam 修改循环）→ `idle`
- `world_book_stage`: `idle` → `generating` | `editing` | `chatting` → `idle`
- `reference_stage`: `idle` → `retrieving` | `extracting` | `editing` → `idle`
- `style_stage`: `idle` → `distilling` | `viewing` → `idle`

**Session State 管理：** ~15 个 session_state key，分散在多处初始化

**依赖：** Streamlit, `src/writing_assistant/*`, `src/ui/*`

**可精简点：**
- 单体文件——可将侧边栏、理解对齐、协作流水线、世界书 UI 各自提取为独立模块
- Session state 初始化逻辑重复分散在 3 处（`ensure_memory`、`update_document_text`、全局初始化区）
- 状态机用字符串常量，无枚举类型保护，容易拼写错误

---

## 数据流图

```
用户输入 (.docx / 文本框)
        │
        ▼
  app.py (Streamlit GUI)
        │
        ├─→ UnderstandingAgent.run() ──→ 理解概括（用户审阅纠偏）
        │                                    │
        │                                    ▼
        ├─→ SettingFeedbackAgent.run()  ←── understanding 参数
        ├─→ ImagePromptAgent.run()      ←── understanding 参数
        ├─→ ContinuationAgent.run()     ←── understanding 参数
        │       │
        │       ├─→ StoryKnowledgeGraph (从文档提取 Setting+Events)
        │       ├─→ ValidatorPipeline.validate()  (符号逻辑校验)
        │       └─→ Reflection 循环修正
        │
        ├─→ WritingOptimizer.run()      ←── understanding 参数
        │
        ├─→ CollaborativeWritingPipeline.run()
        │       ├─→ ResearchAgent → DuckDuckGo → LLM 提炼 → ResearchBrief
        │       ├─→ PlotAgent → PlotOutline (用户可编辑)
        │       ├─→ LanguageAgent → 成文
        │       ├─→ ValidatorPipeline.validate() → 修正
        │       └─→ 用户审阅 ──打回──→ RedteamAgent → 审稿报告 → LanguageAgent.revise() → 再次送审
        │
        └─→ WorldBookAgent
                ├─→ generate() → WorldBook
                ├─→ refine() → WorldBook (多轮对话)
                └─→ to_markdown()
                        │
                        ▼
                  WorldBook.to_knowledge_graph()
                        │
                        ▼
                  ValidatorPipeline(world_book=...) 增强校验
```

## 依赖关系

```
models.py          ← 零依赖（仅 pydantic）
llm_client.py      ← openai, dotenv, pydantic
knowledge_graph.py ← models
search_tool.py     ← duckduckgo-search
docx_io.py         ← python-docx
world_book.py      ← knowledge_graph, models
world_book_validators.py ← knowledge_graph, llm_client, models, validators, world_book
world_book_agent.py ← llm_client, models, world_book
reference_agent.py  ← llm_client, models, search_tool
style_distiller.py  ← llm_client, models
validators.py      ← knowledge_graph, models（导出信号词/extract_rule_keywords 供 world_book_validators 复用）
agents.py          ← knowledge_graph, llm_client, models, validators
collaborative_agents.py ← agents, llm_client, models, search_tool, validators
memory.py          ← knowledge_graph, models
__init__.py        ← 汇总所有公开符号
app.py             ← 所有模块 + streamlit
```

## 关键设计模式

1. **结构化输出：** LLM 输出通过 prompt 注入 JSON Schema → `chat_completion_json()` 解析 → Pydantic 验证。不使用 API native `response_format`。
2. **Reflection 循环：** 生成 → 提取事件到 KG → 校验 → 若有违规则修正，最多 N 次迭代。
3. **世界书增强校验：** ValidatorPipeline 可注入 WorldBook，自动追加两个世界书校验器。
4. **理解对齐：** 所有功能在执行前先生成「理解概括」→ 用户审阅纠偏 → 纠偏后的理解作为参数传入 Agent。
5. **多阶段协作：** 协作流水线分阶段展示中间产物（调研简报 → 情节纲要 → 成文），用户可在每阶段编辑补充；成文送用户审阅，被打回时 RedteamAgent 结合用户意见挑刺，LanguageAgent 按审稿报告修改后再次送审。

## 测试覆盖

`tests/test_basic.py` — 31 个测试函数，覆盖：
- 模块导入
- KG 构建 + 校验器违规检出
- .docx 读写
- DocumentMemory CRUD + 序列化
- Agent 类引用 + 参数签名检查
- 协作流水线参数签名检查（含 RedteamAgent / revise / run_redteam / run_revise）
- RedteamReport 模型 + CollaborativeWritingResult 红队字段
- WorldBook 创建/规则管理/序列化/KG 构建/校验器集成
- DocumentMemory world_book 字段

**无 LLM 依赖**——所有测试可在无 API Key 环境下运行。
