# 写作助理 Agent

> 基于 DeepSeek API 的写作辅助工具，集成 **.docx 文档编辑器**、**世界wiki 知识库**、**上下文记忆**与**符号逻辑校验**，支持设定评价、文生图提示词、段落优化、自动续写与多智能体协作写作。

## ✨ 核心功能

- [x] **.docx 文档编辑**：上传、编辑、下载 Word 文档。
- [x] **上下文记忆**：维护当前文档、选中段落、世界wiki 与操作历史，支持导出/导入 JSON 记忆文件。
- [x] **设定评价**：直接对编辑器中的整篇文档进行坦率、专业的设定评审。
- [x] **生图 / 优化写作**：对复制到「选中段落」框内的文段生成图片提示词或优化文字；优化结果可一键替换原文。
- [x] **自动续写**：读取文档末尾上下文续写，带 Reflection 循环 + 符号逻辑校验。
- [x] **三智能体协作写作**：ResearchAgent 联网调研 → PlotAgent 情节编排 → LanguageAgent 语言润色；成文可打回，RedteamAgent 挑刺后由 LanguageAgent 修改再审。
- [x] **世界wiki（WorldWiki）**：维基百科式设定知识库——每个条目一页（信息框 + Markdown 正文 + 交叉链接），多智能体摄入生成、对话维护、增量更新、体检与统一修复、整本 Markdown 人工编辑。
- [x] **世界推演（WorldSimulation）**：以 wiki 规则为公理、知识图谱为初始状态，LLM 逐拍提议候选节拍，符号校验 + 戏剧性评分束搜索推演，轨迹注入 PlotAgent 增强情节编排（侧边栏开关，默认关闭）。
- [x] **集群审议（EditorCouncil）**：多位编辑 Agent 从不同角度并行审阅整篇文档，主编聚合输出综合评价报告；改写指导可缓存并自动注入协作改写。
- [x] **共创续写（CoCreation）**：chatbot 对话式共创——每轮「用户走向提示 → 三智能体成文 → 用户可编辑文段」，编辑记录纳入后续上下文。
- [x] **同人模式（Reference）**：检索或提炼参考作品（原著）设定，作为上下文注入各创作 Agent。
- [x] **二重身（StyleSkill）**：把写作风格蒸馏为可复用 skill，按作者持久化到 `data/styles/`，全局激活后注入各创作 Agent。
- [x] **作品repo（WorkStore）**：多作品持续化维护——每作品独立目录（文档 + 记忆 + wiki/ + 快照），启动自动加载、切换自动保存、节流自动快照 + 手动快照恢复。
- [x] **符号逻辑校验**：通过轻量级知识图谱检查角色一致性、能力边界、世界规则冲突、时间线矛盾；世界wiki 信息框编译进 KG 增强校验。

## 🛠️ 技术栈

- Python 3.10+
- DeepSeek API（OpenAI 兼容接口）
- `openai` SDK
- `pydantic`（结构化输出校验）
- `streamlit`（Web GUI）
- `python-docx`（.docx 读写）
- `ddgs`（DuckDuckGo 系联网搜索；无 ddgs 包时代码自动回退 `duckduckgo_search`）
- `python-dotenv`（环境变量管理）

## 🚀 快速开始

> 💡 **Windows 小白用户**：建议先看 `使用说明.txt`——双击 `一键安装.bat` 完成安装，之后每次双击 `启动写作助理.bat` 即可使用，无需手动执行下面的命令。

### 环境要求

- Python 3.10+
- DeepSeek API Key

### 安装依赖

```bash
pip install -r requirements.txt
```

### 配置 API 密钥

```bash
# 创建 .env 文件
cp .env.example .env

# 编辑 .env，填入你的 DeepSeek API Key
```

`.env` 示例：

```bash
LLM_MODEL_ID=deepseek-v4-flash
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_API_KEY=«redacted:sk-…»
LLM_TIMEOUT=60
```

### 启动 Web GUI

```bash
streamlit run app.py
```

然后在浏览器中打开显示的地址。

## 📖 使用流程

### 1. 打开或创建文档

- **上传 .docx**：从侧边栏上传现有 Word 文档。
- **加载示例**：点击「加载示例文档」查看演示内容。
- **直接编辑**：在主编辑区输入或修改文本。
- **下载 .docx**：编辑完成后点击「下载为 .docx」。
- **作品repo**：侧边栏「作品库」可新建/切换作品，切换自动保存；支持手动快照与恢复。

### 2. 设定评价

文档准备就绪后，点击侧边栏「📝 设定评价」，系统会对整篇文档进行专业评审。

### 3. 生图 / 优化选中段落

1. 在主编辑区中选中需要处理的文段。
2. 将选中的文段复制到侧边栏「✂️ 选中段落」输入框。
3. 选择图片类型与目标模型，点击「🎨 生成图片提示词」。
4. 或点击「✨ 优化写作」，优化后可选择「替换原文」。

> 注：Streamlit 原生组件无法直接捕获文本框中的鼠标选区，因此采用手动复制到「选中段落」框的交互方式。

### 4. 续写

点击侧边栏「📖 续写」，系统会从文档末尾自动续写，并提供「追加到文档」按钮。

### 5. 三智能体协作写作

点击侧边栏「🤝 三智能体协作续写」或「🤝 三智能体协作改写」：

1. **ResearchAgent**：基于 DuckDuckGo 联网搜索，自动提炼与故事相关的硬核知识与现实原型。
2. **PlotAgent**：结合调研结果与原文，生成情节走向与风格编排纲要。
3. **LanguageAgent**：基于纲要与知识，撰写润色后的成文段落。

系统会展示三个 Agent 的中间产物，以及最终成文。成文可「追加到文档」或「下载成文」；若打回，RedteamAgent 结合你的意见挑刺，LanguageAgent 按审稿报告修改后再次送审。

### 6. 世界wiki

侧边栏「世界wiki」区：

- **生成/摄入**：从当前文档自动建一套 wiki（长文档走「规划 → 并行撰写 → 主编聚合」多智能体管线）。
- **维护**：对话式维护（只送目录+相关页，省 token）；「🔄更新」按文档新增文本增量维护；「⚡天意干预」以长篇设定文件为 canon 增量重构。
- **浏览与编辑**：整本 Markdown 浏览、单页编辑、人工 Markdown 编辑（可逆序列化）。
- **体检**：默认快速模式（确定性结构检查 + 摘要初筛 + 疑似页深查，省 token）；可勾选「深度体检」整本逐字检查。问题可排入修复队列，「🛠️统一修复」单次 LLM 调用批量完成。

### 7. 集群审议 / 共创续写 / 世界推演

- **集群审议**：多位编辑并行审稿 + 主编聚合；「改写指导」可缓存并自动注入协作改写。
- **共创续写**：对话式逐轮共创，每轮走向由你把控，成文可编辑后再入文档。
- **世界推演**：侧边栏开关启用后，协作写作前先做束搜索世界推演，轨迹作为情节骨架参考。

### 8. 同人模式与二重身

- **同人模式**：指定参考作品，智能检索/手动编辑/从文本提炼其设定，注入各创作功能。
- **二重身**：从文档蒸馏某位作者的写作风格为 skill，激活后各创作功能自动模仿该风格。

### 9. 上下文记忆

- **保存记忆**：将当前文档、世界wiki 与操作历史导出为 JSON。
- **加载记忆**：上传之前保存的 JSON 文件，恢复完整工作状态。

## 🔍 符号逻辑校验规则

- **角色生死一致性**：死亡角色不应在后续事件中出场。
- **能力边界检查**：角色使用的能力必须在其设定范围内。
- **世界规则冲突**：事件不能违背明确的世界规则（含世界wiki「规则」类页面编译出的规则）。
- **时间线矛盾**：同一角色在同一时间不应出现在多个地点。
- **设定一致性**：事件涉及的角色/地点应在世界wiki 中有定义。

## 📁 项目结构

```
写作助理Agent/
├── app.py                      # Streamlit Web GUI（任务控制台布局）
├── main.ipynb                  # Jupyter 演示
├── scripts/probe_issue.py      # 临时调试探针（需 API Key，非测试）
├── README.md                   # 项目说明
├── AGENTS.md                   # 供 AI 编码代理阅读的项目说明
├── CLAUDE.md                   # 模块速查与重构记录
├── requirements.txt            # 依赖
├── .env.example                # API 配置模板
├── 使用说明.txt                 # Windows 小白使用说明
├── 一键安装.bat / 启动写作助理.bat
├── .streamlit/config.toml      # Streamlit 暗色主题基底
├── .gitignore
├── src/ui/                     # 表现层（NASA 朋克主题，无交互状态）
│   └── nasa_punk.py            # 全局 CSS + 区段头/模块标签/遥测条组件
├── src/writing_assistant/      # 核心包
│   ├── llm_client.py           # DeepSeek 客户端
│   ├── models.py               # Pydantic 模型
│   ├── knowledge_graph.py      # 轻量级知识图谱
│   ├── validators.py           # 符号逻辑校验器
│   ├── world_wiki.py           # 世界wiki 知识库（CRUD/KG 编译/Markdown 可逆编辑）
│   ├── world_wiki_validators.py# wiki 规则校验器 + 设定一致性校验器
│   ├── world_wiki_agent.py     # wiki 维护 Agent（摄入/对话维护/增量更新/体检/天意干预）
│   ├── agents.py               # 写作 Agent（评价/生图/续写/优化/理解对齐）
│   ├── collaborative_agents.py # 三智能体协作流水线（含 Redteam 打回循环）
│   ├── council_agents.py       # 集群审议（多编辑并行审阅 + 主编聚合）
│   ├── cocreation_agent.py     # 共创续写会话
│   ├── simulation_agent.py     # 世界推演（束搜索 + 确定性状态应用）
│   ├── reference_agent.py      # 同人模式参考作品检索/提炼
│   ├── style_distiller.py      # 二重身风格蒸馏与持久化
│   ├── memory.py               # 上下文记忆
│   ├── work_store.py           # 作品repo 持久层（注册表/快照）
│   ├── docx_io.py              # .docx 读写
│   └── search_tool.py          # ddgs 搜索工具（后端降级链 + 线程池并发）
├── data/examples/              # 示例数据
├── data/styles/                # 已蒸馏的写作风格 skill（运行时产物）
├── data/works/                 # 作品repo 数据（运行时产物）
├── outputs/                    # 生成结果与记忆文件
└── tests/                      # 测试脚本
```

## 🧪 测试

```bash
# 基础测试（无需 API Key，62 个测试函数）
python tests/test_basic.py
```

> Windows 控制台为 GBK 编码时，需先设置 `PYTHONIOENCODING=utf-8` 再运行，否则测试输出中的 emoji 会报 `UnicodeEncodeError`。

## 🙏 致谢

感谢 Datawhale 社区和 Hello-Agents 项目提供的 Agent 范式参考！
