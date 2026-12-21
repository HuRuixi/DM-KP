---
title: Streamlit 交互界面
kind: spec
protected: false
module: Streamlit 交互界面
sources:
- app.py
- src/ui/__init__.py
- src/ui/nasa_punk.py
- .streamlit/config.toml
---

# Streamlit 交互界面规范（spec）

## 模块边界与职责
- `app.py`：Streamlit 入口，负责页面配置、`session_state` 维护、业务编排。
- `src/ui/nasa_punk.py`：纯表现层，只做全局 CSS 注入与 HTML 展示组件；**不持有任何 Streamlit widget key / `session_state` 状态**（见模块 docstring）。
- `src/ui/__init__.py`：UI 包导出层，通过 `__all__` 暴露 `NASA_PUNK_CSS, deck_header, inject_theme, module_label, pixel_clock, status_chip, telemetry_strip`。
- `.streamlit/config.toml`：Streamlit 原生主题，与 NASA 朋克 CSS 令牌对齐。

## 页面与导入规范
- `app.py` 设置 `PROJECT_ROOT = Path(__file__).resolve().parent`，并把 `PROJECT_ROOT / "src"` 插入 `sys.path`，之后才 `from writing_assistant import ...`。
- UI 组件固定从 `ui.nasa_punk` 导入；在 `app.py` 中导入 `deck_header, inject_theme, module_label, pixel_clock, telemetry_strip`。
- 页面配置顺序：先 `st.set_page_config(...)`，再 `inject_theme()`。
- 配置参数：
  - `page_title="写作助理 · WRITING DECK"`
  - `page_icon="✍️"`
  - `layout="wide"`
  - `initial_sidebar_state="expanded"`
- 示例文档路径固定为 `data/examples/sample_setting.txt`；不存在时返回空字符串。

## 会话状态与缓存
| 项目 | 约定 |
|---|---|
| memory 单例 | `st.session_state["memory"]` 存放唯一 `DocumentMemory`；通过 `ensure_memory()` 创建/获取 |
| LLM 客户端 | `@st.cache_resource` 缓存 `get_client(model_id, base_url, api_key, timeout=60)` 返回 `DeepSeekClient`，避免重复创建 |
| 更新文档 | 必须调用 `update_document_text(new_text, filename="")`：调用 `memory.update_document`，同时把 `st.session_state["document_editor"]` 设为 `new_text`、`st.session_state["selected_text_input"]` 置空 |
| 状态失效 | 文档/选区变更后清空结果、理解、协作、共创状态；`update_document_text` 依次调用 `reset_results()`、`reset_understanding_state()`、`reset_collab_state()`、`reset_cocreation_state()` |
| 操作历史 | 通过 `record_action(action, input_summary, output_summary)` 写入 `memory.record` |

## 结果状态默认值
`_result_defaults()` 定义结果项默认值，`reset_results()` 按此字典写回 `session_state`：

| Key | 默认值 |
|---|---|
| `feedback_result` | `""` |
| `image_prompts` | `[]` |
| `optimization_result` | `None` |
| `continuation_result` | `None` |
| `collaborative_result` | `None` |
| `collab_result_mode` | `"continue"` |

## UI 表现层约定
- `src/ui/nasa_punk.py` 导入 `html.escape`，动态 HTML 内容必须转义。
- 组件均为纯展示组件：`deck_header`（区段头）、`module_label`（模块标签）、`pixel_clock`（像素时钟）、`telemetry_strip`（遥测条）、`status_chip`（状态芯片）、`inject_theme`（注入 CSS）。
- 组件不读写 widget key，不触碰 `session_state`；交互状态只由 `app.py` 管理。

## NASA 朋克 CSS 令牌
| CSS 变量 | 值 |
|---|---|
| `--np-bg` / `--np-bg-2` | `#05070D` / `#0A0E17` |
| `--np-panel` / `--np-panel-2` | `#0D1420` / `#111A2A` |
| `--np-line` | `#1E2A3F` |
| `--np-blue` | `#0B3D91` |
| `--np-orange` | `#FC3D21` |
| `--np-amber` | `#FFB000` |
| `--np-ice` / `--np-muted` | `#E8F1FF` / `#7A8BA8` |
| `--np-crt` | `#BFFF00` |
| `--np-mono` | `"Space Mono", ui-monospace, "Cascadia Mono", Consolas, "Courier New", monospace` |

## 视觉规则（来自 `nasa_punk.py` CSS）
- 背景：`#05070D` + 细网格 + 顶部 NASA 蓝径向辉光。
- 标题：等宽字体、大写、`letter-spacing:0.12em`；`h3` 带 `3px` 橙色左边框、`padding-left:10px`、字号 `0.98rem`。
- 面板：`div[data-testid="stVerticalBlockBorderWrapper"]` 使用 `--np-panel` 背景、`1px solid var(--np-crt)` 边框、`4px` 圆角、CRT 辉光。
- 侧边栏：背景 `#070B14`，右边框 `1px solid var(--np-crt)`，外发光。
- 按钮：`stButton` / `stDownloadButton` / `stFileUploader button` 统一等宽、大写、`font-size:0.78rem`、`letter-spacing:0.08em`、`1px` CRT 边框。
- 字体：经 CSS `@import` 引入 Google Fonts `Space Mono` + `VT323`。

## 主题配置（.streamlit/config.toml）
| 配置 | 值 |
|---|---|
| base | `"dark"` |
| primaryColor | `"#FC3D21"` |
| backgroundColor | `"#05070D"` |
| secondaryBackgroundColor | `"#0D1420"` |
| textColor | `"#E8F1FF"` |
| font | `"monospace"` |

主题与 CSS 令牌一致：`primaryColor`=橙、`backgroundColor`=`--np-bg`、`secondaryBackgroundColor`=`--np-panel`、`textColor`=`--np-ice`、`font`=等宽。

## 代码风格
- 函数带 docstring，使用类型注解；示例：`def load_example_document() -> str`、`def update_document_text(new_text: str, filename: str = "") -> None`。
- 字符串使用双引号；常量大写（`PROJECT_ROOT`、`NASA_PUNK_CSS`）；私有函数下划线前缀（`_result_defaults`）。
- `src/ui/__init__.py` 显式定义 `__all__` 控制导出。
- 状态 key 使用 snake_case：`document_editor`、`selected_text_input`、`memory`。
