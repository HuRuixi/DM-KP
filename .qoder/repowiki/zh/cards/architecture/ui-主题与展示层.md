---
title: UI 主题与展示层
kind: architecture
protected: false
module: UI 主题与展示层
sources:
- src/ui/__init__.py
- src/ui/nasa_punk.py
---

# UI 主题与展示层架构

## 模块定位
- 包路径：`src/ui/`，属于 `src` 下的**纯表现层**模块，不承载任何业务状态或交互逻辑。
- 职责：为 Streamlit 应用提供「NASA 朋克」（任务控制台）风格的全局 CSS 主题，以及若干可复用的静态 HTML 展示组件。
- 边界：所有组件均为**无状态纯函数/常量**；不管理 `st.session_state`，不生成 `key`，不影响 Streamlit widget 的交互生命周期。

## 对外接口
`src/ui/__init__.py` 定义了包的公开 API，全部来自 `src/ui/nasa_punk.py`。

| 导出项 | 类型 | 说明 |
| --- | --- | --- |
| `NASA_PUNK_CSS` | 常量（str） | 完整全局 CSS 字符串，含设计令牌与组件样式 |
| `inject_theme` | 函数 | 注入主题（推测将 CSS 写入 `st.markdown`） |
| `deck_header` | 函数 | 区段头（HUD 面板标题） |
| `module_label` | 函数 | 模块标签 |
| `status_chip` | 函数 | 状态芯片 |
| `telemetry_strip` | 函数 | 遥测数据条 |
| `pixel_clock` | 函数 | 像素风时钟 |

> `__init__.py` 通过 `__all__` 显式声明，外部应仅导入上述 7 个成员。

## 依赖关系
- 唯一第三方依赖：`streamlit`（CSS 注入通过 `st.markdown` 或类似机制实现，函数签名依赖 `st`）。
- 标准库依赖：`html.escape`（确保 HTML 组件中传入内容被转义，防注入）。
- 外部资源：Google Fonts（`Space Mono` 与 `VT323`），通过 CSS `@import` 加载。

## 关键设计决策
1. **纯表现层约束**：组件不触碰 `key`/`session_state`，可安全嵌入任何业务页面，不影响状态管理。
2. **设计令牌驱动**：通过 `:root` CSS 变量（`--np-*`）统一定义色彩、辉光、字体，主题可全局一致性替换。
3. **深空视觉体系**：
   - 背景：`#05070D` 深空底 + 细网格线性渐变 + 顶部蓝色径向辉光；
   - 主色：NASA 蓝 `#0B3D91`、国际橙 `#FC3D21`、琥珀 `#FFB000`；
   - 强调：CRT 荧光绿 `#BFFF00` 用于边框/辉光；
   - 文字：冰蓝 `#E8F1FF`，等宽字体（Space Mono）。
4. **组件 HTML 转义**：使用 `html.escape` 处理动态文本，避免 XSS 与样式破坏。
5. **以 `data-testid` 定位覆盖**：针对 Streamlit 原生元素（`stApp`、`stHeader`、`stSidebar`、`stVerticalBlockBorderWrapper`、`stButton` 等）做精确样式注入，不发生全局 DOM 污染。

## 使用建议
- 消费方导入路径：`from src.ui import inject_theme, deck_header, status_chip`。
- 主题注入应在应用启动时调用一次；纯组件可随时在页面任意位置渲染。
- 如需扩展新展示组件，保持无状态函数式写法，并补充到 `__all__`。
