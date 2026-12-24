# DM-KP 单人跑团平台 & 写作助理

> 复用原写作助理的叙事与世界 Wiki 引擎，转型为 **FastAPI + React/TypeScript** 的单人跑团平台（LLM DM/KP + 可选 AI 同伴），并将原写作助理整合为 **写作工坊（Studio）** 模块。

## ✨ 核心能力

### 🎲 单人跑团平台（Web UI）
- **可插拔规则集**：通用规则轻量核心 + 五套内置规则集：
  - **CoC 7e（KP）**：d100 技能/属性检定（困难/极难/大成功/大失败）、奖惩骰、理智检定（`成功损失/失败损失` + 疯狂提示）、幸运检定、3d6×5 / (2d6+6)×5 随机建卡。
  - **D&D 5e-lite（DM）**：d20 + 属性调整值 + 熟练加值 vs DC、优劣势、自然 20/1、攻击/豁免/伤害骰、4d6 去最低建卡。
  - **赛博朋克 RED（精简，GM）**：1d10 + 属性 + 技能等级 vs DV（严格大于成功）、爆骰/坏骰、重伤（-2）/致命伤（-4）与死亡豁免、重创伤害（≥2 个 6 点 +5）、人性流失与 `EMP`/赛博精神病联动。
  - **赛博朋克 RED（2049，GM）**：复用 RED 精简的全部检定、建卡、伤势与人性机制，默认加载《赛博朋克：潜龙腾渊》2049 世界 Wiki。
  - **Freeform（自由跑团）**：d20 vs 默认 DC 12，无数值表依赖。
- **单次可流式 DM 协议（`<<<STATE>>>`）**：旁白正文 SSE 实时逐字输出，状态补丁/角色表变更/检定请求/行动建议/场景信息/Wiki 笔记隐藏在标记之后，绝不泄露给前端。
- **可插拔架构管道（`src/trpg/pipeline/`）**：重构为「正式世界状态 → 结构化世界状态 → 同伴发言调度 / 独立角色 Agent → 历史记录与记忆维护 → 长期记忆检索 / 世界 Wiki 动态检索 / 近期完整消息 / 玩家输入 → 上下文管理器与检查器 → DM Agent → 规则与骰子引擎 → 状态变更校验 → 正式世界状态」闭环，11 个环节均定义抽象基类（ABC）保留升级接口：
  - 动态 Wiki 检索（词频 + 1 跳交叉链接扩展）与长期记忆检索（结构化 `MemoryEntry` + 已折叠历史原句）。
  - 上下文检查器（预算裁剪、健康警告、私密段脱敏）可通过 `GET /api/sessions/{id}/inspector` 与右侧「检视」面板查看。
  - 状态变更校验器补全 CoC7 / D&D5e / Cyberpunk RED 规范技能词表，自动纠偏同义词（如「侦察」→「感知」/「侦查」）与武器别名（如「步枪」→「长枪」），检测世界变量覆写冲突与极性反转，拦截虚空技能并由 `readjudicate_check` 自动重新裁定，禁止封闭规则集凭空创建新技能字段。
  - 同伴调度移除 `natural` 与单同伴 `pooled` 策略的强制发言兜底，加入在场判断（`is_character_present`）、防自点名、修复后的 1 回合连麦冷却窗口、台词防误触 OOC 守卫与 OOC/记忆可见性严格隔离（亲历 `witnessed` / 听闻 `hearsay` / 私人 `private`）。
  - **资产台账、装备修正去重、游戏时钟、个人终端与 RED 职业模板**：新增 `src/trpg/assets.py`（`AST-0001` 唯一编号与变更审计 + `effect_key` 去重取最高加成）、`src/trpg/world_clock.py`（统一游戏时钟推进日期/预约/长期工程）、`src/trpg/terminal.py`（个人终端待办与零剧透智能助理），以及 Cyberpunk RED 10 大职业建卡模板与属性/技能预算校验。
  - **开放世界备团模式（`prep_mode="open_world"`）**：允许 DM/KP 按势力局势与自由委托推进沙盒战役，不强制安排三幕剧情。
  - **耦合反派 / 势力时钟（`src/writing_assistant/adversary.py`，双端共用）**：依据 Monteiro & Mustaro (2012)「Villain's Map」思路，采用连续势能累积 + 跨格冷却（防抢戏刷屏）、满格非门禁软升级、锚定注册制与幅度 clamp（防虚空造势力）、OOC 修正冻结自动步进，以及 TRPG 端 `to_public_dict()` 严密防剧透。Studio 端接入 `WorldSimulationAgent`、`collab_plot` 与续写工具，支持 Wiki/设定一键锚定提取与推演同步。
  - **低维可观测量延迟状态轨迹（`src/writing_assistant/trajectory.py`，双端共用）**：依据 Doxas et al. (2023) 的 Takens 延迟嵌入定理，纯 Python 确定性计算四元组 `(tension_s, involvement_x, location, mood)`（零 LLM 输出负担、步数 < 2 彻底静默、连接符用 `⇢` 防误触检定），仅作中性惯性观测并附带反过度约束声明；TRPG 端 OOC 修正自动静默并原地回调/重置，Studio 端实时从当前正文与共创定稿（优先 `edited_text`）重算，绝不残留陈旧惯性。
  - **叙事压力 $s$ 相变节拍器（`src/writing_assistant/pacer.py`，双端共用 · 测试特性 Beta）**：依据 Monteiro & Mustaro (2012) 双分岔临界点（`s1=0.34 / s2=0.58`）确定性累积压力标量并提供软性三幕节奏提示（第一幕停滞温和提示、第二幕分岔代价、第三幕收束伏笔）；提供**系统全局总开关（`DMKP_PHASE_PACER=0` / 设置页 `/api/settings/features`）+ 单局会话开关 + 单部作品开关**三层随时关闭机制。
- **LangGraph 显式状态图、软/硬自适应门禁与 OOC 修正**：编译后的 `StateGraph`（23 节点，含 `readjudicate_check` 非法检定自动重裁定）默认采用 **软门禁（`soft`）**，不锁死玩家输入（仅发 `gate_notice` 提醒），支持切换 **严格门禁（`strict`）**；严格区分 **`ooc_query`（只问规则，零世界状态变更且保留挂起检定）** 与 **`correction`（强制纠错）**，二者均可穿透任意门禁。提供 `GET /api/trpg/graph` 导出拓扑、组件清单与 Mermaid 图。
- **统一角色库与多格式角色导入（`/characters` & `/api/characters`）**：打通跑团主角（PC `Persona`）、AI 同伴 / NPC（`CharacterCard`）、规则集数值表（`CharacterSheet`）与写作工坊/Wiki 角色（`StoryCharacter` / `WikiPage`），与旧 `/api/cards` 100% 共享存储；支持自动识别导入 **SillyTavern `.png` 角色卡图片**（`tEXt`/`zTXt`/`iTXt` 嵌入块）、**SillyTavern V1/V2/V3/Pygmalion JSON**、**骰娘 `.st` / `。st` 录卡属性串**（自动识别 CoC7/D&D5e/Cyberpunk RED 并建表）、**结构化 Markdown**、**世界 Wiki 角色页批量提取**、**单条/批量 JSON**、**跨模块一键提取**（模组/跑团存档/工坊作品）及 **LLM 自由设定直出锻造**。
- **预埋基础世界观 Wiki & 隐式备团**：`data/preset_wikis/` 内置 CoC 7e、D&D 5e、Cyberpunk RED 与《赛博朋克：潜龙腾渊》2049 四套基础世界观 Wiki，开放玩家在开团向导或主桌 Wiki 抽屉一键导入/合并；开团前 DM/KP 会自动暗中备团，隐式生成幕后故事大纲（`dm_outline`，严禁下发前端）并挑选重点查阅的基础 Wiki 条目注入每轮叙事。
- **原创开团模组**：`data/modules/` 内置《雾灯旧档》（CoC 7e 调查）、《余烬地窖》（D&D 5e-lite 地城）、《霓虹旧债》（Cyberpunk RED 街头任务）与《康陶利剑 · 101 V0.1》（赛博朋克 RED 2049 开放世界外勤开局），KP/DM/GM 私密信息 `secrets` 仅注入模型，永不下发前端。
- **世界 Wiki 抽屉**：跑团过程中自动/手动增量维护，支持浏览、编辑、沉淀导出回作品库（`WorkStore`）。

### 🛠️ 写作工坊 Studio（`/studio/*`）
原写作助理全部核心能力已整合进 Web 平台：
- 作品库管理（新建/切换/重命名/删除）
- 主文本 / 设定文本双通道编辑与 `.docx` 上传下载
- 手动快照（创建/恢复/删除）
- **三智能体协作流水线 + 世界推演 + 红队审校**：ResearchAgent 联网调研 → 可选 WorldSimulationAgent 束搜索推演 → PlotAgent 情节编排 → LanguageAgent 成文校验 → RedteamAgent 打回挑刺与修订循环 → 一键追加定稿
- **共创续写（CoCreation）**：多轮对话式共创，支持逐轮编辑（修改自动纳入后续上下文）、重生成最新轮、一键同步至正文
- **设定注入（理解对齐 / 同人模式 / 二重身风格）**：`UnderstandingAgent` 理解纠偏、`ReferenceAgent` 原著检索/提炼、`DistillationAgent` + `SkillStore` 风格蒸馏与激活，自动注入全部写作工具与协作/共创流程
- 世界 Wiki 全流程（生成、主文本增量更新、天意干预、对话维护、体检与批量修复、整本 Markdown 可逆编辑、单页 CRUD）
- 写作工具：设定评价、续写、优化、文生图提示词、集群审议

> 原有 Streamlit 入口 `app.py` / `trpg_app.py` 仍保留可用。

---

## 🚀 快速开始

### 1. 环境准备
- Python 3.10+（已在 Python 3.15 实测通过 `.venv` 全量安装）
- Node.js 18+ & npm（构建前端 SPA）
- OpenAI 兼容 API Key（如 DeepSeek；离线体验可设置 `DMKP_FAKE_LLM=1`）

```powershell
# 创建虚拟环境并安装 Python 依赖
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 构建前端静态产物（产出 web/dist）
cd web
npm install
npm run build
cd ..
```

### 2. 配置密钥（可选）
复制 `.env.example` 为 `.env`，填入 `LLM_API_KEY` / `LLM_MODEL_ID` / `LLM_BASE_URL`。也可在启动后于浏览器「设置」页进行内存级临时覆盖（不落盘）。

### 3. 启动平台
- **Windows 一键启动**：双击 `启动跑团平台.bat`（自动检测并构建 `web/dist`，随后启动服务并打开 `http://127.0.0.1:8765`）。
- **命令行启动（生产/预览模式）**：
  ```powershell
  $env:PYTHONIOENCODING='utf-8'
  .venv\Scripts\python.exe -m server
  ```
- **离线模拟模式（无需 API Key）**：
  ```powershell
  $env:PYTHONIOENCODING='utf-8'
  $env:DMKP_FAKE_LLM='1'
  .venv\Scripts\python.exe -m server
  ```
- **前后端热更新开发**：
  终端 1 运行 `.venv\Scripts\python.exe -m server`；终端 2 运行 `cd web; npm run dev`（Vite 代理 `/api` → `http://127.0.0.1:8765`）。

---

## 📁 目录结构

```text
DM-KP/
├── docs/PLATFORM_SPEC.md     # 平台架构、数据模型、SSE 与 REST API 契约
├── server/                   # FastAPI 后端（__main__.py 启动，托管 web/dist）
│   ├── app.py                # 应用装配、CORS、SPA fallback
│   ├── deps.py               # 数据目录、Fake/真实 LLM 客户端、内存覆盖、并发锁
│   └── routers/              # system / rulesets / characters / cards / sessions / studio
├── web/                      # Vite + React 18 + TS SPA 前端（#FC3D21 深色桌面风）
│   └── src/
│       ├── api/              # types.ts / client.ts (fetch+ReadableStream SSE) / studio.ts
│       ├── components/       # Layout / Markdown / CheckCard / SheetEditor / WikiDrawer
│       ├── pages/            # Lobby / NewSession / Tabletop / Cards(统一角色库) / Settings / studio/
│       └── store/tabletop.ts # Zustand 流式主桌状态与 LangGraph 门禁同步
├── src/trpg/                 # TRPG 引擎核心
│   ├── rules/                # 可插拔规则集（base / coc7 / dnd5e / cpred / freeform；含规范技能词表）
│   ├── pipeline/             # 可插拔架构管道（interfaces / input_classifier / retrievers / context_manager / validator / scheduler）
│   ├── models.py             # 统一角色、角色表、记忆条目（含可见性隔离）、资产、时钟、终端与补丁模型
│   ├── assets.py             # 唯一编号资产台账（AST-0001）与装备修正去重引擎
│   ├── world_clock.py        # 统一游戏时钟（日期、预约、长期工程）
│   ├── terminal.py           # 个人终端仪表盘与零剧透智能助理
│   ├── graph.py              # LangGraph 跑团交互状态图（23 节点、软/硬门禁与条件路由）
│   ├── characters.py         # 统一角色库 CharacterLibrary、跨模块互转与多格式角色导入器
│   ├── dice.py               # 骰子引擎与辅助函数
│   ├── prompts.py            # SillyTavern 骨架 + <<<STATE>>> 协议 + 摘要提示
│   ├── dm_agent.py           # 流式标记过滤与 DM Agent
│   ├── character_agent.py    # AI 同伴流式扮演与防串戏截断
│   ├── session.py            # TRPGSession.play() 统一事件流 / undo / 摘要折叠
│   ├── modules.py            # 原创模组加载器
│   └── fake_llm.py           # 离线模拟 LLM（测试与演示）
├── src/writing_assistant/    # 原写作助理核心引擎（新增 chat_completion_stream）
├── data/modules/             # 原创模组 JSON（纳入 git）
├── tests/                    # 无 Key / 无外网测试脚本（共 168 个用例）
│   ├── test_basic.py         # 86 个基础与旧功能回归测试（含 BUG-001 注解审计、耦合反派时钟、Takens 状态轨迹、相变节拍器与推演集成）
│   ├── test_trpg_engine.py   # 54 个规则集/LangGraph软硬门禁/防幻觉/18项专项回归/反派时钟/Takens 轨迹/相变节拍器/动态检索/调度/角色导入测试
│   ├── test_server.py        # 15 个 FastAPI/SSE/锁/脱敏/检视器/资产/时钟/终端/记忆隔离/反派时钟/Takens 轨迹/相变节拍器/统一角色库集成测试
│   └── test_studio_api.py    # 13 个写作工坊 API 测试（含反派时钟、耦合推演、实时状态轨迹与相变节拍器）
├── app.py / trpg_app.py      # 保留的原 Streamlit 入口
└── 启动跑团平台.bat          # Windows 一键启动脚本
```

---

## 🧪 运行测试

全部测试均不依赖 API Key 或外网（Windows 需设置 `PYTHONIOENCODING=utf-8`）：

```powershell
$env:PYTHONIOENCODING='utf-8'
.venv\Scripts\python.exe tests\test_basic.py
.venv\Scripts\python.exe tests\test_trpg_engine.py
.venv\Scripts\python.exe tests\test_server.py
.venv\Scripts\python.exe tests\test_studio_api.py

cd web; npm run build
```

---

## 🙏 致谢

感谢 Datawhale 社区和 Hello-Agents 项目提供的 Agent 范式参考！
