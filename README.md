# DM-KP 单人跑团平台 & 写作助理

> 复用原写作助理的叙事与世界 Wiki 引擎，转型为 **FastAPI + React/TypeScript** 的单人跑团平台（LLM DM/KP + 可选 AI 同伴），并将原写作助理整合为 **写作工坊（Studio）** 模块。

## ✨ 核心能力

### 🎲 单人跑团平台（Web UI）
- **可插拔规则集**：通用规则轻量核心 + 四套内置规则集：
  - **CoC 7e（KP）**：d100 技能/属性检定（困难/极难/大成功/大失败）、奖惩骰、理智检定（`成功损失/失败损失` + 疯狂提示）、幸运检定、3d6×5 / (2d6+6)×5 随机建卡。
  - **D&D 5e-lite（DM）**：d20 + 属性调整值 + 熟练加值 vs DC、优劣势、自然 20/1、攻击/豁免/伤害骰、4d6 去最低建卡。
  - **赛博朋克 RED（精简，GM）**：1d10 + 属性 + 技能等级 vs DV（严格大于成功）、爆骰/坏骰、重伤（-2）/致命伤（-4）与死亡豁免、重创伤害（≥2 个 6 点 +5）、人性流失与 `EMP`/赛博精神病联动。
  - **Freeform（自由跑团）**：d20 vs 默认 DC 12，无数值表依赖。
- **单次可流式 DM 协议（`<<<STATE>>>`）**：旁白正文 SSE 实时逐字输出，状态补丁/角色表变更/检定请求/行动建议/场景信息/Wiki 笔记隐藏在标记之后，绝不泄露给前端。
- **完整回合编排**：支持开团种子 Wiki、待检定挂起与手动 🎲 掷骰续演、`auto_roll` 自动结算、NPC 检定立即结算、最多 1 次 DM 后续演绎、死亡角色自动跳过、撤销上一步（快照上限 10）、滚动剧情摘要（超过 ~6000 字自动折叠）。
- **AI 同伴与角色卡库**：复用 `CharacterAgent` 与三种发言调度策略（`natural`/`list`/`pooled`）；支持 CRUD、SillyTavern V1/V2/V3 JSON 导入、设定直出锻造角色卡。
- **预埋基础世界观 Wiki & 隐式备团**：`data/preset_wikis/` 内置 CoC 7e、D&D 5e、Cyberpunk RED 三套基础世界观 Wiki，开放玩家在开团向导或主桌 Wiki 抽屉一键导入/合并；开团前 DM/KP 会自动暗中备团，隐式生成幕后故事大纲（`dm_outline`，严禁下发前端）并挑选重点查阅的基础 Wiki 条目注入每轮叙事。
- **原创开团模组**：`data/modules/` 内置《雾灯旧档》（CoC 7e 调查）、《余烬地窖》（D&D 5e-lite 地城）与《霓虹旧债》（Cyberpunk RED 街头任务），KP/DM/GM 私密信息 `secrets` 仅注入模型，永不下发前端。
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
│   └── routers/              # system / rulesets / cards / sessions / studio
├── web/                      # Vite + React 18 + TS SPA 前端（#FC3D21 深色桌面风）
│   └── src/
│       ├── api/              # types.ts / client.ts (fetch+ReadableStream SSE) / studio.ts
│       ├── components/       # Layout / Markdown / CheckCard / SheetEditor / WikiDrawer
│       ├── pages/            # Lobby / NewSession / Tabletop / Cards / Settings / studio/
│       └── store/tabletop.ts # Zustand 流式主桌状态
├── src/trpg/                 # TRPG 引擎核心
│   ├── rules/                # 可插拔规则集（base / coc7 / dnd5e / cpred / freeform）
│   ├── models.py             # 角色表、检定、补丁、会话模型（向后兼容旧存档）
│   ├── dice.py               # 骰子引擎与辅助函数
│   ├── prompts.py            # SillyTavern 骨架 + <<<STATE>>> 协议 + 摘要提示
│   ├── dm_agent.py           # 流式标记过滤与 DM Agent
│   ├── character_agent.py    # AI 同伴流式扮演与防串戏截断
│   ├── session.py            # TRPGSession.play() 统一事件流 / undo / 摘要折叠
│   ├── modules.py            # 原创模组加载器
│   └── fake_llm.py           # 离线模拟 LLM（测试与演示）
├── src/writing_assistant/    # 原写作助理核心引擎（新增 chat_completion_stream）
├── data/modules/             # 原创模组 JSON（纳入 git）
├── tests/                    # 无 Key / 无外网测试脚本（共 142 个用例）
│   ├── test_basic.py         # 82 个基础与旧功能回归测试
│   ├── test_trpg_engine.py   # 40 个规则集/流式协议/会话引擎/备团测试
│   ├── test_server.py        # 10 个 FastAPI/SSE/锁/脱敏/预埋Wiki集成测试
│   └── test_studio_api.py    # 10 个写作工坊 API 测试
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
