# DM-KP 单人跑团平台 — 架构与接口契约（PLATFORM_SPEC）

> 所有 Swarm worker 共同遵守的单一事实源。修改契约字段或接口签名前，先在公告板协调。

## 0. 总体目标与环境

- **栈**：FastAPI 后端（复用 `src/trpg` + `src/writing_assistant`，由 **LangGraph `StateGraph`** 编排跑团交互流程与四重门禁）+ Vite + React 18 + TypeScript SPA 前端（SSE 流式叙事）。
- **规则集**：规则轻量通用核心 + 可插拔规则集，内置 **CoC 7e（KP）**、**D&D 5e-lite（DM）**、**赛博朋克 RED 精简（GM）**、**freeform（自由跑团）**。
- **单人模式**：1 位人类玩家角色（PC）+ LLM DM/KP + 可选 AI 同伴 NPC（复用 `CharacterAgent`）。
- **写作工坊（Studio）**：原写作助理能力整合至 `/studio/*` 与 `/api/studio/*`。
- **原 Streamlit 入口**：`app.py`、`trpg_app.py` 保留不动；保持 `trpg_app.py` 与新引擎兼容可导入/运行。
- **Python 环境**：仓库根目录 `.venv/Scripts/python.exe`（由 coordinator 在 Phase 0 创建）；运行测试统一加 `PYTHONIOENCODING=utf-8`。
- **代码约定**：注释 / docstring / GUI 文案一律中文；标识符用英文；分节注释用 `# -------------------- 标题 --------------------`；所有测试不依赖 API Key 或外网。
- **安全红线**：绝不读取或提交 `.env`；API Key 仅内存中临时覆盖，绝不落盘；`secrets`（KP 私密信息）与 `turn_snapshots` 绝不返回给玩家 UI。

---

## 1. 引擎数据模型（`src/trpg/models.py`）

所有新增字段均须提供默认值，保证旧版 `session.json` 向后兼容加载。

- `Resource`: `{ current: int, max: int }`
- `CharacterSheet`:
  - `name: str`
  - `ruleset: str = "freeform"`
  - `attributes: Dict[str, int] = {}`
  - `skills: Dict[str, int] = {}`
  - `resources: Dict[str, Resource] = {}`
  - `derived: Dict[str, int] = {}`（如 AC / 先攻 / 熟练加值 / MOV / DB 等）
  - `inventory: List[str] = []`
  - `conditions: List[str] = []`
  - `notes: str = ""`
- `Persona` 新增：`sheet: Optional[CharacterSheet] = None`
- `CharacterKind = Literal["pc", "companion", "npc", "any"]`
- `CharacterCard`（同时作为**统一角色库**数据模型，100% 兼容原 `/api/cards`）：
  - 新增统一角色元数据（均有默认值）：`id: str = ""`, `kind: CharacterKind = "companion"`, `ruleset: str = ""`, `aliases: List[str] = []`, `species: str = "人类"`, `status: str = "存活"`, `abilities: List[str] = []`, `goals: List[str] = []`, `affiliations: List[str] = []`, `source_format: str = "manual"`, `updated_at: str = ""`
  - `sheet: Optional[CharacterSheet] = None`（主角 / 同伴 / NPC 均可带规则集角色表）
- `CheckRequest`:
  - `id: str`（短 uuid 默认工厂）
  - `actor: str`
  - `kind: Literal["skill", "attribute", "save", "attack", "sanity", "luck", "damage", "custom"]`
  - `target: str = ""`（技能/属性/武器/目标名）
  - `difficulty: Literal["regular", "hard", "extreme"] = "regular"`
  - `dc: Optional[int] = None`
  - `modifier: int = 0`
  - `advantage: Literal["none", "advantage", "disadvantage", "bonus", "penalty"] = "none"`
  - `dice: Optional[str] = None`（伤害/自定义骰/SAN 损失如 `"1/1d6"`）
  - `reason: str = ""`
- `CheckResult`:
  - `request: CheckRequest`
  - `rolls: List[int]`
  - `total: int`
  - `target_value: Optional[int] = None`
  - `outcome: Literal["critical", "extreme", "hard", "success", "failure", "fumble"]`
  - `success: bool`
  - `detail: str`
  - `applied: List[str] = []`
- `SheetChange`: `{ actor: str, stat: str, op: Literal["add", "set"] = "add", value: str }`（`value` 可为整数字符串或骰子表达式如 `"-1d6"`）
- `SceneInfo`: `{ location: str = "", time: str = "", mood: str = "" }`
- `SessionPatch` 保留 `narration / state_changes / wiki_notes`，新增：
  - `sheet_changes: List[SheetChange] = []`
  - `check_requests: List[CheckRequest] = []`
  - `suggested_actions: List[str] = []`（2–4 条行动建议）
  - `scene: Optional[SceneInfo] = None`
- `ChatMessage` 保留 `name / kind / content / timestamp`，新增：
  - `id: str`（短 uuid 默认工厂）
  - `meta: Dict[str, Any] = {}`（如 `{"check": CheckResult.model_dump()}` 供前端渲染骰子卡片）
- `SessionState` 保留原有字段，新增：
  - `ruleset: str = "freeform"`
  - `module_id: str = ""`
  - `summary: str = ""`（滚动剧情摘要）
  - `summary_upto: int = 0`（已摘要到的消息下标）
  - `secrets: str = ""`（KP 私密信息，**严禁下发给前端**）
  - `scene: SceneInfo = Field(default_factory=SceneInfo)`
  - `pending_checks: List[CheckRequest] = []`
  - `auto_roll: bool = False`
  - `suggested_actions: List[str] = []`
  - `phase: Literal["idle", "awaiting_roll", "ended"] = "idle"`（LangGraph 阶段锁门禁状态）
  - `ended_reason: str = ""`（触发终局门禁的原因说明）
  - `last_graph_trace: List[str] = []`（最近一次回合经过的 LangGraph 节点轨迹）
  - `dm_outline: str = ""`（开团前隐式备团大纲，**严禁下发给前端**）
  - `turn_snapshots: List[Dict[str, Any]] = []`（最近 ≤10 条 `{ "message_count": int, "state_json": str }`，供撤销，**严禁下发给前端**）

---

## 2. 可插拔规则集（`src/trpg/rules/`）

目录：`base.py`、`coc7.py`、`dnd5e.py`、`freeform.py`、`__init__.py`（注册表：`get_ruleset(ruleset_id: str) -> Ruleset`、`list_rulesets() -> List[Dict[str, str]]`）。

`Ruleset` 抽象基类：
- 属性：`id`, `name`, `gm_title`（`"KP"` / `"DM"` / `"主持人"`）
- `default_sheet(name: str) -> CharacterSheet`
- `random_sheet(name: str, rng: random.Random = ...) -> CharacterSheet`
- `resolve(req: CheckRequest, sheet: Optional[CharacterSheet], rng: random.Random = ...) -> CheckResult`
- `apply_change(sheet: CharacterSheet, change: SheetChange, rng: random.Random = ...) -> str`
  - 数值 clamp 在合理范围（资源 `[0, max]`）
  - HP 归 0 自动追加状态（如 `濒死`/`昏迷`）
  - CoC SAN 归 0 自动追加 `永久疯狂`；单次 SAN 损失 ≥5 在返回说明中附带 `临时疯狂` 提示
- `prompt_rules() -> str`（简洁中文规则要点与何时发起检定，注入 DM prompt）
- `sheet_summary(sheet: CharacterSheet) -> str`（简洁中文人物卡摘要，注入 DM prompt）

各规则集要点（原创表述，不照搬版权书原文）：
- **CoC 7e (`coc7`)**：`gm_title="KP"`。`d100 ≤ 目标值`；困难 = `目标//2`，极难 = `目标//5`；`1` = 大成功；大失败 = `100`（目标 `<50` 时 `96–100`）；支持 `bonus`/`penalty` 奖惩骰（多掷十位骰取优/劣）；理智检定 `dice` 格式 `"成功损失/失败损失"`（如 `"1/1d6"` 或 `"0/1d3"`）；幸运检定；随机建卡：`STR/CON/DEX/APP/POW` 为 `3d6×5`，`SIZ/INT/EDU` 为 `(2d6+6)×5`，`HP=(CON+SIZ)//10`，`MP=POW//5`，`SAN=POW`，`LUCK=3d6×5`；中文常用技能（侦查、聆听、图书馆使用、心理学、闪避、斗殴、潜行、说服、话术、急救、锁匠、医学、神秘学、克苏鲁神话、射击、驾驶、信用评级、历史等）。
- **D&D 5e-lite (`dnd5e`)**：`gm_title="DM"`。`d20 + 属性调整值 (+ 熟练加值若熟练)` vs `dc`；支持 `advantage`/`disadvantage`；自然 20 大成功 / 自然 1 大失败；攻击检定 vs 目标 AC（`dc`）；豁免检定；伤害骰（`damage` + `dice`）；随机建卡：六维 `4d6` 去最低；资源 `HP`，衍生 `AC`、`先攻`、`熟练加值` 等。
- **赛博朋克 RED（精简）(`cpred`)**：`gm_title="GM"`。`1d10 + 属性 + 技能等级 + 修正 + 伤势惩罚` vs **DV**（严格大于成功，平手失败）；自然 10 爆骰（+1d10，成功则大成功），自然 1 坏骰（-1d10，失败则大失败）；`difficulty` 映射 regular=13 / hard=17 / extreme=21；优劣势分别 ±2；伤势惩罚（重伤 -2 / 致命伤 -4，死亡豁免不受影响）；死亡豁免（`kind='save'`、`target='死亡豁免'`：`d10 + 死亡豁免惩罚 < BODY`，自然 10 必败）；伤害掷骰 ≥2 个 6 点触发重创 +5；`kind='sanity'` 用于人性流失并同步降低 `EMP`，HUM 归零附加「赛博精神病」。
- **Freeform (`freeform`)**：`gm_title="主持人"`。`d20 + modifier` vs `dc`（默认 12），无角色表依赖。

骰子工具（`src/trpg/dice.py`）：保留原有 `roll(notation, rng=None) -> Tuple[int, str]` 签名，新增辅助函数（如 `roll_keep_highest`、`roll_d100_bonus_penalty`、`eval_value_expr`）。

---

## 3. DM 输出协议与流式客户端

### 3.1 `DeepSeekClient.chat_completion_stream`（`src/writing_assistant/llm_client.py`）
- 新增方法：`chat_completion_stream(self, messages, temperature=0.7, max_tokens=None) -> Iterator[str]`
- 不改动现有方法；流式出错抛 `LLMError`。

### 3.2 单次调用可流式协议（`src/trpg/prompts.py` + `src/trpg/dm_agent.py`）
- `build_dm_messages(state)` 保留 SillyTavern 分段骨架，并追加：规则集 `prompt_rules()`、角色表摘要 `sheet_summary`、当前场景 `scene`、滚动剧情摘要 `summary`、KP 私密信息 `secrets`（明确要求“绝不直接向玩家剧透”）、以及最近待演绎的检定结果。
- 要求 DM 先输出旁白正文（≤400 字），然后单独一行输出标记：
  ```
  <<<STATE>>>
  ```
  随后输出**唯一一个** JSON 对象，包含键：`state_changes`, `sheet_changes`, `check_requests`, `suggested_actions`, `scene`, `wiki_notes`。
- 解析函数：`split_dm_output(text: str) -> Tuple[str, dict]`
  - 无标记或 JSON 无法解析时：整段作为旁白，补丁为空字典（静默容错，不向用户报错）。
- 流式发射器须扣留尾部可能是 `<<<STATE>>>` 前缀的字符，确保标记及 JSON 绝不泄露到 UI `token` 事件。
- 保留 `DMAgent.narrate(state) -> SessionPatch`（非流式，复用同一协议），并新增 `narrate_stream(...)` 供 `TRPGSession.play` 使用。

### 3.3 `FakeLLMClient`（`src/trpg/fake_llm.py`）
- 鸭子类型兼容 `DeepSeekClient`：`chat_completion`、`chat_completion_json`、`structured_output`、`chat_completion_stream`。
- 返回中文预设内容；DM 文本使用 `<<<STATE>>>` 协议并周期性发出 `check_requests`（涵盖玩家检定），用于无 Key 测试与 `DMKP_FAKE_LLM=1` 模式。

---

## 4. 可插拔架构管道（`src/trpg/pipeline/`）、LangGraph 状态图与软/硬门禁（`src/trpg/graph.py` + `src/trpg/session.py`）

### 4.1 可插拔架构管道（11 个升级槽位 ABC）
`TRPGPipeline` 聚合以下 11 个抽象接口（含共享反派时钟、低维状态轨迹与实验性相变节拍器，均可独立替换升级）：
- `InputClassifier`（默认 `RuleBasedInputClassifier`）：识别 `/ooc`、显式 `correct` 与自然语言规则/技能/数值修正指令，**严格区分 `ooc_query`（只读问答，零状态变更且保留挂起检定如 `/ooc 保留检定，只问规则`）与 `correction`（强制纠错）**；内置角色扮演台词守卫防普通对话误触发场外修正（如「我告诉凯特，现在很安全」）。
- `WorldStateProjector`（默认 `DefaultWorldStateProjector`）：投影结构化世界状态视图与 PC 可用技能白名单。
- `DynamicWikiRetriever`（默认 `KeywordDynamicWikiRetriever`）：按场景、近期消息与待检定动态召回 Wiki（含 1 跳交叉链接扩展）。
- `LongTermMemoryRetriever`（默认 `KeywordLongTermMemoryRetriever`）：检索 `MemoryEntry` 与已折叠历史原句；支持按 `visibility`（`public`/`witnessed`/`hearsay`/`private`）严格隔离角色记忆，并过滤 `ooc` 与非在场消息。
- `MemoryMaintainer`（默认 `DefaultMemoryMaintainer`）：确定性沉淀修正/线索/重要检定记忆并维护滚动摘要折叠。
- `ContextManager`（默认 `DefaultContextManager`）：汇聚五路输入、执行优先级预算裁剪、健康检查警告与私密段（`secrets`/`dm_outline`）脱敏。
- `StateChangeValidator`（默认 `DefaultStateChangeValidator`）：基于规则集规范技能词表纠偏同义词（如 `侦察`→`感知`/`侦查`）、处理武器别名映射（如 `步枪`→`长枪`）、检测世界变量覆写冲突与极性反转（`_var_history` 审计）、拦截虚空技能检定并标记 `needs_check_readjudication` 触发自动重裁定、禁止封闭规则集凭空创建新技能字段。
- `CompanionScheduler`（默认 `DefaultCompanionScheduler`）：仅扫描最新玩家/DM 消息防自点名，加入在场判断（`is_character_present` 与否定/离场提及拦截）、修复 1 回合连麦冷却窗口（剥离本轮尾部 `user`+`dm` 后统计）与 OOC 静默，**彻底移除 `natural` 与单同伴 `pooled` 强制发言兜底**。
- `AdversaryController`（默认 `DefaultAdversaryController`，复用共享内核 `src/writing_assistant/adversary.py` 的 `CoupledMapAdversaryEngine`）：**耦合反派 / 势力时钟（Villain's Map）**——势能连续累积 + 跨格冷却（防抢戏刷屏）、满格仅标记 `climax` 软升级（绝不锁门禁/判负）、锚定注册制 + 校验器拦截虚空势力与幅度 clamp、OOC 修正冻结自动步进、`to_public_dict()` 严格剥离 `secret_agenda` 与未揭露真名。
- `TrajectoryObserver`（默认 `DeterministicTakensObserver`，复用 `src/writing_assistant/trajectory.py`）：低维可观测量 `(tension_s, involvement_x, location, mood)` 延迟轨迹观测，零 LLM 输出负担、OOC 修正静默纠偏。
- `PhaseTransitionPacer`（默认 `MonteiroBifurcationPacer`，复用 `src/writing_assistant/pacer.py`）：实验性 Beta 双分岔相变节拍器（全局/会话/作品三层可关闭）。

### 4.2 `TRPGSession.play(action: dict) -> Iterator[dict]`（LangGraph 23 节点驱动）
`action`：`{ "type": "start"|"say"|"continue"|"roll"|"regenerate"|"speak"|"reopen"|"correct"|"dismiss_checks", "text"?: str, "character"?: str, "check_ids"?: List[str], "force"?: bool }`

- 状态图串联 `entry_gate` → `context_assemble` → `dm_narrate` → `validate_patch` →（`readjudicate_check`）→ `check_dispatch_gate` →（`context_assemble_followup` → `dm_followup` → `validate_followup_patch`）→ `pc_vital_gate` → `companion_schedule_gate` →（`companions_act` | 自然静默）→ `end_round` → `finalize`。
- 当非法/幻觉检定被 `validate_patch` 拦截时，条件路由自动进入 `readjudicate_check` 节点重新裁定合理属性/技能检定，确保关键检定不会静默丢失。
- **开放世界备团模式（`prep_mode="open_world"`）**：支持 DM/KP 按势力局势与自由委托推进沙盒战役，不强制安排三幕剧情。
- **软/硬自适应门禁**：`SessionState.gate_mode` 默认 `"soft"`（待检定或终局下发新行动不死锁，发射 `gate_notice` 并自动解封推进）；切为 `"strict"` 后启用严格拦截（`gate_blocked`）。**OOC / 修正指令（`correct` / `/ooc` / 自然语言纠错）在任何模式下均享有最高通行权**。
- **资产台账、装备修正去重、统一游戏时钟与个人终端**：
  - `src/trpg/assets.py`：唯一编号资产台账（`AST-0001`、`AssetChangeRecord` 变更原因审计）与 `compute_equipment_modifiers`（按归属/可用性/位置/相关性结算并按 `effect_key` 去重取最高值，输出 `modifier_breakdown`）。
  - `src/trpg/world_clock.py`：统一游戏时钟（`GameClock`、`ScheduledAppointment`、`LongTermProject`），按行动耗时推进日期、预约与工程进度。
  - `src/trpg/terminal.py`：个人终端仪表盘、待办 CRUD 与零剧透智能助理（严格过滤 `secrets`/`dm_outline`/未揭露反派信息）。
- `dismiss_checks` 可随时取消挂起检定；`regenerate` 会顺带清理当前挂起的争议检定。
- 保留 `user_say` / `dm_continue` / `character_speak` / `regenerate_last` 薄封装与 `undo_last_turn()`。

### 4.2 原创模组（`src/trpg/modules.py` + `data/modules/*.json`）
- 存放在 `data/modules/`（**纳入 git**，不在被忽略的 `data/trpg/` 下）。
- 至少 2 个原创短篇模组：
  1. 1 个 CoC 1920s 调查模组
  2. 1 个 D&D 低等级地城模组
- 字段：`id`, `title`, `ruleset`, `tagline`, `scenario`（玩家可见）, `secrets`（KP/DM 私密）, `opening_hook`, `persona`（预生成 PC 含 `sheet`）, `companions`（同伴 `CharacterCard` 列表，可选带 `sheet`）。

---

## 5. SSE 事件协议（`POST /api/sessions/{id}/turn`）

每条事件格式：`data: <json>\n\n`，JSON 均含 `type` 字段：

| type | payload |
|---|---|
| `message_start` | `{ "type": "message_start", "id": str, "name": str, "kind": "dm"\|"character"\|"user"\|"system" }` |
| `token` | `{ "type": "token", "id": str, "text": str }` |
| `message` | `{ "type": "message", "message": ChatMessage }` |
| `check_result` | `{ "type": "check_result", "result": CheckResult }` |
| `check_required` | `{ "type": "check_required", "checks": [CheckRequest, ...] }` |
| `progress` | `{ "type": "progress", "text": str }` |
| `state` | `{ "type": "state", "state": PublicSessionState }`（**剥离 `secrets` 与 `turn_snapshots`**） |
| `wiki_updated` | `{ "type": "wiki_updated", "changed": int, "deleted": int }` |
| `gate_blocked` | `{ "type": "gate_blocked", "code": str, "action": str, "phase": str, "gate_mode": str, "message": str }` |
| `gate_notice` | `{ "type": "gate_notice", "code": str, "phase": str, "gate_mode": str, "message": str }` |
| `context_inspected` | `{ "type": "context_inspected", "report": ContextInspectionReport }`（已脱敏） |
| `validation_report` | `{ "type": "validation_report", "report": ValidationReport }` |
| `adversary_tick` | `{ "type": "adversary_tick", "ticks": [PublicClockTickEvent, ...] }`（已脱敏，不含未揭露真名与幕后阴谋） |
| `error` | `{ "type": "error", "message": str }` |
| `done` | `{ "type": "done" }` |

---

## 6. REST API 契约（`/api`，FastAPI，`server/`）

环境变量：
- `DMKP_FAKE_LLM=1`：强制使用 `FakeLLMClient`（测试与离线演示用）。
- `DMKP_DATA_DIR`：覆盖数据根目录（默认 `data/`；其下 `trpg/`、`works/`、`styles/`）。

### 6.1 平台基础（`api` worker）
- `GET /api/health` → `{ ok, llm_configured, model, fake }`
- `GET /api/trpg/graph` → `{ engine: "langgraph", phases, gate_modes, nodes, edges, gates, components, mermaid }`（LangGraph 23 节点状态图拓扑、软/硬门禁规则、11 个可升级组件清单与 Mermaid 定义）
- `GET /api/sessions/{id}/inspector` → `{ session_id, gate_mode, phase, graph_trace, context_report, validation_report, adversary_enabled, adversary_clocks, trajectory_enabled, observable_trace, trajectory_strip, pacer_enabled, local_pacer_enabled, global_pacer_enabled, pacer, pacer_prompt, memory_count, recent_memories }`（上下文检查器与暗流时钟均已严格脱敏）
- `PATCH /api/sessions/{id}/adversary/{clock_id}` body `{ action: "pause"|"resume"|"rewind"|"advance"|"resolve", step?: int }` → 玩家直接控制幕后态势时钟，返回脱敏状态。
- `POST /api/sessions/{id}/trajectory/reset` → 一键清空会话的低维状态延迟轨迹（Takens 轨迹），消除历史节奏惯性。
- `PATCH /api/sessions/{id}/pacer` body `{ action: "enable"|"disable"|"adjust"|"set"|"reset", delta?: float, value?: float|null }` → 玩家实时控制测试特性「相变节拍器」。
- `GET /api/settings/features` 与 `PUT /api/settings/features` body `{ phase_pacer_enabled?: bool }` → 全局运行态实验性测试特性总开关（亦支持环境变量 `DMKP_PHASE_PACER=0`）。
- Studio 反派时钟与耦合推演：`GET /api/studio/works/{work_id}/adversary`、`PUT /api/studio/works/{work_id}/adversary`、`POST /api/studio/works/{work_id}/adversary/seed`（从 Wiki/KG 确定性锚定提取），`POST /api/studio/works/{work_id}/collab/simulate` 支持 `adversary_enabled`、`trajectory_enabled`、`pacer_enabled` 与 `sync_clocks`。
- Studio 低维状态延迟轨迹：`GET /api/studio/works/{work_id}/trajectory?source=document|cocreation`（实时从当前正文/共创定稿重算，无陈旧缓存）与 `PUT /api/studio/works/{work_id}/trajectory`（开关切换）。
- Studio 相变节拍器（测试特性 Beta）：`GET /api/studio/works/{work_id}/pacer?source=document|cocreation` 与 `PUT /api/studio/works/{work_id}/pacer`（开关与手动压力覆盖值）。
- `GET /api/settings/llm` → `{ model_id, base_url, has_key, key_masked, fake }`（**永不返回明文 Key**）
- `PUT /api/settings/llm` body `{ model_id?, base_url?, api_key? }`（仅内存覆盖，不写磁盘）
- `GET /api/rulesets` → `[{ id, name, gm_title, description }]`
- `GET /api/rulesets/{id}/templates` → Cyberpunk RED 10 大职业建卡模板列表（`CPRED_ROLE_TEMPLATES`）
- `POST /api/rulesets/{id}/sheet/template` body `{ name, role_id }` → 按职业模板生成 `CharacterSheet`
- `POST /api/rulesets/{id}/sheet/validate` body `CharacterSheet` → 校验属性（62 点）与技能预算
- `POST /api/rulesets/{id}/sheet/random` body `{ name }` → `CharacterSheet`
- `GET /api/modules` → 模组摘要列表
- `GET /api/modules/{id}` → 模组详情（注意：前端展示时不要剧透 `secrets`）
- `GET /api/sessions` → 会话列表
- `POST /api/sessions` body `{ title, ruleset, module_id?, scenario, secrets?, persona, persona_character_id?, save_persona_to_library?, companions?, speaker_strategy?, auto_roll?, seed_wiki?, preset_wiki_id?, import_work_id? }` → `{ state, session_id }`（快速返回；重活在 `turn` action `start` 内流式执行）
  - `companions` 支持统一角色库 ID/名称字符串列表或内联 `CharacterCard` 对象列表。
- `POST /api/sessions/{id}/characters/import` body `{ character_id?, content?, format?, role: "companion"\|"pc"\|"wiki_only", sync_wiki? }` → 向进行中会话导入主角/同伴并可选同步写入会话 Wiki。
- `GET /api/sessions/{id}` → `{ state, messages }`（`state` 已剥离 `secrets` 和 `turn_snapshots`）
- `PATCH /api/sessions/{id}` body 可更新 `title / speaker_strategy / auto_roll / muted / wiki_maintain_interval / persona / scene`
- `DELETE /api/sessions/{id}` → `{ ok: true }`
- `POST /api/sessions/{id}/turn` body = action → `text/event-stream`；同会话并发锁，冲突返回 **409**；流结束（含异常）时自动保存会话。
- `POST /api/sessions/{id}/undo` → `{ ok, state, messages }`
- `POST /api/sessions/{id}/dice` body `{ notation }` → `{ total, detail }`（同时记入系统消息）
- `GET /api/sessions/{id}/wiki` → `{ title, pages, index_markdown, version }`
- `PUT /api/sessions/{id}/wiki/pages/{page_id}` body = WikiPage 更新字段
- `POST /api/sessions/{id}/wiki/maintain` → `{ changed, deleted, version }`
- `POST /api/sessions/{id}/wiki/export-to-work` body `{ work_id?, title? }` → `{ work_id, title }`
- **资产台账、游戏时钟、个人终端与角色记忆隔离接口**：
  - `GET /api/sessions/{id}/assets` / `POST /api/sessions/{id}/assets` / `PATCH /api/sessions/{id}/assets/{asset_id}`（唯一编号 `AST-0001` 与变更原因审计）
  - `GET /api/sessions/{id}/clock` / `PATCH /api/sessions/{id}/clock`（推进时间、预约与长期工程管理）
  - `GET /api/sessions/{id}/terminal` / `POST /api/sessions/{id}/terminal/todos` / `PATCH /api/sessions/{id}/terminal/todos/{todo_id}` / `DELETE /api/sessions/{id}/terminal/todos/{todo_id}` / `POST /api/sessions/{id}/terminal/ask`（零剧透智能助理）
  - `GET /api/sessions/{id}/characters/{char_name}/memories` / `POST /api/sessions/{id}/memories`（按 `witnessed`/`hearsay`/`private` 可见性读写与隔离）
- **统一角色库与多格式角色导入（`server/routers/characters.py`，前缀 `/api/characters`，与 `/api/cards` 共享底层存储双向兼容）**：
  - `GET /api/characters`（支持 `?kind=&ruleset=&q=&tag=` 筛选）/ `POST /api/characters`
  - `GET /api/characters/{char_id}`（附带 `as_persona` 与 `as_wiki_page` 跨模块视图）/ `PUT /api/characters/{char_id}` / `DELETE /api/characters/{char_id}`
  - `POST /api/characters/import`：统一多格式文本导入（自动识别 SillyTavern V1/V2/V3/Pygmalion JSON、纯 `CharacterSheet` JSON、写作引擎 `StoryCharacter` JSON、单条/批量 JSON、国内跑团骰娘 `.st`/`。st` 录卡指令串、世界 Wiki 角色页 JSON 或 `<!--wiki-->` Markdown、结构化 `# 角色名` Markdown、LLM 自由文本设定直出 `forge`，支持 `generate_sheet` 自动建表）
  - `POST /api/characters/import-file`：Multipart 文件上传导入（支持 SillyTavern `.png` 角色卡图片提取 `tEXt`/`zTXt`/`iTXt` 中的 `chara`/`ccv3` Base64 块，以及 `.json`/`.md`/`.txt`）
  - `POST /api/characters/import-from-source`：从内置模组（`module`）、跑团存档（`session`）或写作工坊作品 Wiki（`work`）一键提取全部角色入库
  - `POST /api/characters/from-persona`：将玩家主角 `Persona` 快捷存入统一角色库
- 旧兼容接口（保留）：`GET /api/cards`、`GET /api/cards/{name}` / `PUT /api/cards/{name}` / `DELETE /api/cards/{name}`、`POST /api/cards/import`、`POST /api/cards/forge`
- 静态托管：`python -m server`（`server/__main__.py`）监听 `127.0.0.1:8765`；若 `web/dist` 存在则托管于 `/` 并带 SPA fallback。

### 6.2 写作工坊 Studio（`server/routers/studio.py`，前缀 `/api/studio`）
完整写作引擎接入（普通 JSON/表单请求）：
- 作品管理（复用 `WorkStore`）：列表 / 新建 / 激活 / 重命名 / 删除
- 主文本与设定文本：GET / PUT `document_text` 与 `setting_text`
- `.docx` 上传 / 下载（复用 `DocxIO`）
- 快照：列表 / 手动创建 / 恢复 / 删除
- 世界 wiki：生成 / 按主文本更新 / 按设定文本更新（天意干预）/ 对话维护 / 体检 / 批量修复 / Markdown 可逆编辑 + 页面 CRUD
- 上下文注入：理解对齐（`UnderstandingAgent`）、同人模式（`ReferenceAgent` / `ReferenceWork`）、二重身风格（`DistillationAgent` / `SkillStore`），自动注入全部创作工具与协作/共创流程
- 写作工具：`设定评价`（`SettingFeedbackAgent`）、`续写`（`ContinuationAgent`）、`优化`（`WritingOptimizer`）、`文生图提示词`（`ImagePromptAgent`）、`集群审议`（`EditorCouncilAgent`）
- 三智能体协作流水线（`CollaborativeWritingPipeline`）：调研 → 可选世界推演（`WorldSimulationAgent`）→ 情节编排 → 成文校验 → 红队挑刺（`RedteamAgent`）与修订循环 → 追加定稿
- 共创续写（`CoCreationSession`）：多轮对话式共创、轮次人工编辑记录、重生成最新轮、一键追加至正文

---

## 7. 前端路由与主题（`web/`）

- 技术栈：Vite + React 18 + TypeScript + `react-router-dom` + `zustand` + `marked`（不引入重型 UI 框架）。
- 视觉：深色桌面跑团风格，复用强调色 `#FC3D21`，骰子与系统信息使用等宽字体；全中文界面。
- Vite dev 代理：`/api` → `http://127.0.0.1:8765`。
- 路由：
  - `/`：大厅（会话列表、继续/删除、新建入口、角色卡库、设置、工坊）
  - `/new`：开团向导（选规则集 → 选原创模组或自定义背景 → PC 建卡：随机/编辑/设定直出 → 选 AI 同伴 → 选项）
  - `/play/:id`：跑团主桌（书籍式流式日志与分角色样式、输入框+行动建议快捷按钮、待检定横幅与🎲掷骰按钮及动效结果、自由掷骰盘、PC 角色表与资源条、队伍面板、场景顶栏、Wiki 抽屉、撤销/重说/继续、剧情摘要）
  - `/cards`：角色卡库（CRUD、ST JSON 导入、设定直出锻造）
  - `/settings`：LLM 配置与健康状态
  - `/studio/*`：写作工坊（`studio` worker 实现；`web` worker 先建占位页 `web/src/pages/studio/index.tsx` 与路由）
- SSE 客户端：使用 `fetch` + `ReadableStream` POST 解析（不使用 `EventSource`）。

---

## 8. 文件归属矩阵（严格遵守；跨界修改前先在公告板沟通）

| worker | 归属文件 |
|---|---|
| `engine` | `src/trpg/**`（含 `rules/`、`fake_llm.py`、`modules.py`）、`src/writing_assistant/llm_client.py`（仅新增流式方法）、`data/modules/**`、`tests/test_trpg_engine.py`、`tests/test_basic.py`（仅当 TRPG 签名合法变化时更新断言）、保持 `trpg_app.py` 兼容 |
| `api` | `server/**`（除 `server/routers/studio.py`）、`tests/test_server.py` |
| `web` | `web/**`（除 `web/src/pages/studio/**`、`web/src/api/studio.ts`） |
| `studio` | `server/routers/studio.py`、`tests/test_studio_api.py`、`web/src/pages/studio/**`、`web/src/api/studio.ts` |
| `coordinator` | `requirements.txt`、`.gitignore`、`docs/**`、`AGENTS.md`、`README.md`、`CLAUDE.md`、`启动跑团平台.bat`、git 提交 |
