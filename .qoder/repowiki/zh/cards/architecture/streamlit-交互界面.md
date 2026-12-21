---
title: Streamlit 交互界面
kind: architecture
protected: false
module: Streamlit 交互界面
sources:
- app.py
- src/ui/__init__.py
- src/ui/nasa_punk.py
- .streamlit/config.toml
---

# 写作助理 Streamlit 交互界面 — 架构卡片

## 模块定位
- **入口**：`app.py`，通过 `streamlit run app.py` 启动；页面标题「写作助理 · WRITING DECK」。
- **表现层包**：`src/ui/`，仅提供主题与展示组件，**不持有交互状态**。
- **主题配置**：`.streamlit/config.toml`，静态配置 dark theme；`src/ui/nasa_punk.py` 通过 `inject_theme()` 注入运行时 CSS。

## 架构分层

| 层级 | 文件 | 是否持有状态 | 职责 |
|---|---|---|---|
| 应用编排层 | `app.py` | 是（`st.session_state`） | 页面配置、`DeepSeekClient` 缓存、协作流水线构造、编辑器同步、wiki 更新 |
| 表现组件层 | `src/ui/__init__.py` | 否 | 统一导出 `nasa_punk` 组件 |
| 主题/展示层 | `src/ui/nasa_punk.py` | 否 | 全局 CSS 注入、纯展示 HTML 组件 |
| Streamlit 静态配置 | `.streamlit/config.toml` | 否 | 基础主题：颜色、字体、dark 模式 |

## 关键接口

| 接口 | 文件位置 | 说明 |
|---|---|---|
| `st.set_page_config(...)` | `app.py` | `layout="wide"`、`initial_sidebar_state="expanded"`、图标 ✍️ |
| `inject_theme()` | `app.py` 调用；`src/ui/nasa_punk.py` 实现 | 注入 `NASA_PUNK_CSS` |
| `get_client(model_id, base_url, api_key, timeout=None)` | `app.py` | `@st.cache_resource` 缓存 LLM 客户端；`timeout` 缺省读取 `LLM_TIMEOUT` 环境变量 |
| `get_pipeline() -> CollaborativeWritingPipeline` | `app.py` | 统一入口；使用全局 `client` 与 `st.session_state.world_wiki` |
| `get_wiki_agent() -> WorldWikiAgent` | `app.py` | 构造世界 wiki 维护 Agent |
| `sync_editor_widget()` | `app.py` | 请求下轮 rerun 同步文档编辑器内容 |
| `sync_setting_editor_widget()` | `app.py` | 请求下轮 rerun 同步设定编辑器内容 |
| `build_full_context(context, understanding) -> str` | `app.py` | 拼接「已确认理解」+「原文上下文」 |
| `render_violations(violations)` | `app.py` | 渲染符号校验违规列表，按 severity/type 展开 |
| `perform_wiki_update()` | `app.py` | 主文本 → wiki 增量更新 |
| `NASA_PUNK_CSS` | `src/ui/nasa_punk.py` | NASA 朋克设计令牌与全局样式 |
| `deck_header / module_label / pixel_clock / status_chip / telemetry_strip` | `src/ui/nasa_punk.py` | 纯展示 HTML 组件，不涉及 widget key/session_state |

## 主题设计
- `.streamlit/config.toml`：
  - `base = "dark"`
  - `primaryColor = "#FC3D21"`
  - `backgroundColor = "#05070D"`
  - `secondaryBackgroundColor = "#0D1420"`
  - `textColor = "#E8F1FF"`
  - `font = "monospace"`
- `NASA_PUNK_CSS` 设计令牌（`src/ui/nasa_punk.py`）：
  - `--np-bg: #05070D`（深空底）
  - `--np-blue: #0B3D91`（NASA 蓝）
  - `--np-orange: #FC3D21`（国际橙）
  - `--np-amber: #FFB000`
  - `--np-crt: #BFFF00`
  - `--np-mono: "Space Mono", ...`
- CSS 目标选择器基于 Streamlit `data-testid`：`stApp`、`stHeader`、`stSidebar`、`stVerticalBlockBorderWrapper`、`stButton` 等。

## 依赖关系
- **标准库**：`json`、`os`、`sys`、`hashlib`、`datetime`、`pathlib`（`app.py`）。
- **外部框架**：`streamlit`（`app.py`、`src/ui/nasa_punk.py`、`.streamlit/config.toml`）。
- **内部业务包**：`writing_assistant`，通过 `sys.path.insert(0, str(PROJECT_ROOT / "src"))` 导入；`app.py` 显式依赖以下符号：
  ```python
  Character, CoCreationSession, CollaborativeWritingPipeline,
  CollaborativeWritingResult, ContinuationAgent, DeepSeekClient,
  DistillationAgent, DocxIO, DocumentMemory, EditorCouncilAgent,
  ImagePromptAgent, LintIssue, PlotOutline, ReferenceAgent,
  ReferenceWork, SettingFeedbackAgent, SkillStore, UnderstandingAgent,
  WikiPage, WIKI_CATEGORIES, WorldRule, WorldSimulationAgent, WorldWiki,
  WorldWikiAgent, WorkStore, WritingOptimizer
  ```
- **网络资源**：`src/ui/nasa_punk.py` 中的 CSS `@import` Google Fonts（Space Mono、VT323）。

## 关键架构决策
1. **表现层与状态层解耦**：`src/ui/` 明确声明「仅表现层，无交互状态」；所有 `st.session_state` 与 widget key 逻辑集中在 `app.py`。
2. **统一流水线入口**：`get_pipeline()` 替代各处重复实例化 `CollaborativeWritingPipeline`，当前依赖 `st.session_state.world_wiki`。
3. **LLM 客户端缓存**：`get_client()` 使用 `@st.cache_resource`，避免每轮 rerun 重复创建 `DeepSeekClient`。
4. **编辑器同步 pending 机制**：`document_editor` 等 widget 一旦实例化，其 session key 即被 Streamlit 锁定；`sync_editor_widget()` / `sync_setting_editor_widget()` 通过 `_pending_*` session 字段，在下一轮 rerun 的 widget 实例化前应用内容。
5. **双层主题**：`.streamlit/config.toml` 负责 Streamlit 静态主题；`inject_theme()` 注入 `NASA_PUNK_CSS` 负责更细粒度的 HUD/终端视觉。

## 实现约束
- `src/ui/nasa_punk.py` 内不得放置 Streamlit widget 的 key 或 session_state 逻辑。
- 需要协作流水线时优先使用 `get_pipeline()`，不要直接实例化 `CollaborativeWritingPipeline`。
- `LLM_TIMEOUT` 环境变量仅影响 `DeepSeekClient` 的缺省超时；显式传入 `timeout` 时优先。
- `perform_wiki_update()` 负责「主文本 → wiki」增量更新，流程包含检测新增文本、LLM 维护、记录主文本锚点。

## 有效范围
- 本卡片仅依据给定 4 个文件片段；`src/ui/nasa_punk.py` 中被截断部分及未出现在片段中的函数签名未展开。
