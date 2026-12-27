# DM-KP 单人跑团平台与写作助理

[跑团 V0.2.1 安装、输入语法与验收清单](docs/V0.2.1.md)

Web 端在同一服务中提供两套工作区。跑团从大厅开局，在桌面进行对话、检定和资源管理。创作请进入「写作工坊」。两套系统分别存档。

## 跑团快速使用

1. 选择规则集、模组、角色和同伴。需要自由探索时选择开放世界备团。已有存档可从大厅继续。
2. 桌面输入行动，等待检定时用检定卡处理。查看世界设定用 Wiki，查看待办、游戏时间与物资用终端。
3. 在「终端 → 重要资产台账 → 管理资产」新增物品，或按编号编辑。两台同名无人机是两个编号。归属填康陶，领用人填凯特，归还时清空领用人。
4. 先登记车辆，再登记箱子并选车辆为容器。移动整车只改车的独立地点。详见 [资产使用与升级](docs/ASSETS.md)。

内置规则包含 CoC 7e、D&D 5e-lite、Cyberpunk RED、RED 2049 及自由叙事。模组与预设世界观分别位于 data/modules 和 data/preset_wikis。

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
- Python 3.10+，建议使用独立虚拟环境
- Node.js 18+ & npm（构建前端 SPA）
- OpenAI 兼容 API Key（如 DeepSeek；离线体验可设置 `DMKP_FAKE_LLM=1`）

```powershell
# 创建虚拟环境并安装 Python 依赖
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 构建前端静态产物（产出 web/dist）
cd web
npm ci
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

## 更新与开发

本次更新包含 Web 源码。覆盖后请重新构建前端并重启后端，旧的 web/dist 不会自动反映所有源码变化。请使用新会话，步骤见 [操作手册](docs/ASSETS.md)。

- [工程入口与修改边界](AGENTS.md)
- [运行、测试和交付](docs/DEVELOPMENT.md)
- [架构和调用链](docs/ARCHITECTURE.md)
- [API 与流式协议](docs/PLATFORM_SPEC.md)
- [数据权威与身份](docs/DATA_MODEL.md)
- [变更记录](docs/CHANGELOG.md)

## 🙏 致谢

感谢 Datawhale 社区和 Hello-Agents 项目提供的 Agent 范式参考！

[康陶 v0.2 安装与开团](docs/V0.2.md)
