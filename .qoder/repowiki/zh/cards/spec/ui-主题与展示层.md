---
title: UI 主题与展示层
kind: spec
protected: false
module: UI 主题与展示层
sources:
- src/ui/__init__.py
- src/ui/nasa_punk.py
---

# UI 主题与展示层（spec）

## 模块定位
- `src/ui/__init__.py`：UI 主题与展示组件包，**仅表现层，无交互状态**。
- `src/ui/nasa_punk.py`：NASA 朋克（任务控制台）Streamlit 主题，负责全局 CSS 注入与纯展示 HTML 组件；不持有任何交互状态，不干预 `key` 与 `session_state` 逻辑。

## 对外接口
- 来源：`src/ui/__init__.py` 的 `__all__`
- 导出项（7 个）：

| 导出名 | 类型/用途 |
|---|---|
| `NASA_PUNK_CSS` | 全局 CSS 主题常量 |
| `deck_header` | 页眉组件 |
| `inject_theme` | 主题注入函数 |
| `module_label` | 模块标签组件 |
| `pixel_clock` | 像素时钟组件 |
| `status_chip` | 状态芯片组件 |
| `telemetry_strip` | 遥测条组件 |

## 文件级约束（`src/ui/nasa_punk.py`）
- 依赖：`streamlit`（别名 `st`）、`html.escape`、`typing`（`Any`、`Iterable`、`Tuple`）。
- 展示组件输出需经 `escape` 转义，避免注入。
- 组件仅返回纯展示 HTML，不包含 Streamlit widget 状态逻辑。

## 设计令牌（CSS 变量）
- 定义于 `NASA_PUNK_CSS` 的 `:root`：

| 变量 | 值 | 含义 |
|---|---|---|
| `--np-bg` | `#05070D` | 深空底 |
| `--np-bg-2` | `#0A0E17` | 次级背景 |
| `--np-panel` | `#0D1420` | 面板底 |
| `--np-panel-2` | `#111A2A` | 次级面板 |
| `--np-line` | `#1E2A3F` | 分隔线 |
| `--np-blue` | `#0B3D91` | NASA 蓝 |
| `--np-orange` | `#FC3D21` | 国际橙 |
| `--np-amber` | `#FFB000` | 琥珀色 |
| `--np-ice` | `#E8F1FF` | 冰蓝文字 |
| `--np-muted` | `#7A8BA8` | 弱化文字 |
| `--np-crt` | `#BFFF00` | CRT 荧光绿 |
| `--np-crt-glow` | 阴影组合 | CRT 外发光 |
| `--np-orange-glow` | 阴影组合 | 橙色外发光 |
| `--np-mono` | 字体栈 | 等宽字体 |

## 视觉规范（依据 `NASA_PUNK_CSS` 已给出部分）
- **全局背景**：深空底 + 细网格（44px 间隔）+ 顶部蓝色径向辉光。
- **文字颜色**：默认 `--np-ice`；链接 `--np-amber`；选区背景橙色半透明。
- **标题体系**：`h1`~`h5` 使用等宽字体、大写、字距 `0.12em`；`h3` 左侧橙色 3px 边框、左内边距 10px。
- **侧边栏**：背景 `#070B14`，右侧 CRT 绿色边框 + 绿色阴影。
- **面板**：`stVerticalBlockBorderWrapper` 使用 `--np-panel` 背景、CRT 绿边框、圆角 4px、CRT 辉光。
- **按钮**（`stButton`、`stDownloadButton`、`stFileUploader` 内按钮）：等宽字体、大写、字距 `0.08em`，深色背景 + CRT 绿边框。
- **顶部装饰**：`stHeader` 透明，`stDecoration` 隐藏。

## 关键决策
- 所有样式集中在 `NASA_PUNK_CSS`，通过 `inject_theme` 注入，保持组件函数纯净。
- 展示组件与 Streamlit widget 解耦，便于独立测试与复用。
- 设计令牌统一管理颜色/字体/发光效果，避免魔法值散落。
