"""NASA 朋克（任务控制台）Streamlit 主题。

仅负责表现层：全局 CSS 注入与纯展示 HTML 组件（区段头、模块标签、遥测条、状态芯片）。
不持有任何交互状态，所有 Streamlit widget 的 key 与 session_state 逻辑不受影响。
"""

from html import escape
from typing import Any, Iterable, Tuple

import streamlit as st

# 设计令牌：深空底 / NASA 蓝 / 国际橙 / 琥珀 CRT / 冰蓝文字
NASA_PUNK_CSS = """
@import url('https://fonts.googleapis.com/css2?family=Space+Mono:wght@400;700&family=VT323&display=swap');

:root {
  --np-bg: #05070D;
  --np-bg-2: #0A0E17;
  --np-panel: #0D1420;
  --np-panel-2: #111A2A;
  --np-line: #1E2A3F;
  --np-blue: #0B3D91;
  --np-orange: #FC3D21;
  --np-amber: #FFB000;
  --np-ice: #E8F1FF;
  --np-muted: #7A8BA8;
  --np-crt: #BFFF00;
  --np-crt-glow: 0 0 8px rgba(191, 255, 0, 0.22), inset 0 0 12px rgba(191, 255, 0, 0.05);
  --np-orange-glow: 0 0 8px rgba(252, 61, 33, 0.32), inset 0 0 12px rgba(252, 61, 33, 0.07);
  --np-mono: "Space Mono", ui-monospace, "Cascadia Mono", Consolas, "Courier New", monospace;
}

/* ---------- 基底：深空 + 细网格 + 顶部蓝色辉光 ---------- */
.stApp {
  background-color: var(--np-bg);
  background-image:
    radial-gradient(ellipse 90% 45% at 50% -8%, rgba(11, 61, 145, 0.28), transparent),
    linear-gradient(rgba(30, 42, 63, 0.16) 1px, transparent 1px),
    linear-gradient(90deg, rgba(30, 42, 63, 0.16) 1px, transparent 1px);
  background-size: 100% 100%, 44px 44px, 44px 44px;
  color: var(--np-ice);
}
.stApp p, .stApp li, .stApp label, .stApp span, .stApp td, .stApp th,
.stApp [data-testid="stMarkdownContainer"] {
  color: var(--np-ice);
}
.stApp a { color: var(--np-amber); }
::selection { background: rgba(252, 61, 33, 0.35); }

/* 顶部条与默认装饰 */
header[data-testid="stHeader"] { background: transparent; }
div[data-testid="stDecoration"] { display: none; }

/* ---------- 标题体系：等宽 + 大写 + 加字距 ---------- */
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5 {
  font-family: var(--np-mono);
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--np-ice);
}
.stApp h3 {
  font-size: 0.98rem;
  border-left: 3px solid var(--np-orange);
  padding-left: 10px;
}
.stApp hr { border-color: var(--np-line); }

/* ---------- 侧边栏：深空藏青 ---------- */
section[data-testid="stSidebar"] {
  background: #070B14;
  border-right: 1px solid var(--np-crt);
  box-shadow: 4px 0 12px rgba(191, 255, 0, 0.12);
}
section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p {
  color: var(--np-ice);
}

/* ---------- 面板：带边框容器 = HUD 面板 ---------- */
div[data-testid="stVerticalBlockBorderWrapper"] {
  background: var(--np-panel);
  border: 1px solid var(--np-crt);
  border-radius: 4px;
  box-shadow: var(--np-crt-glow);
}

/* ---------- 按钮：终端风格 ---------- */
div[data-testid="stButton"] button,
div[data-testid="stDownloadButton"] button,
div[data-testid="stFileUploader"] button {
  font-family: var(--np-mono);
  text-transform: uppercase;
  letter-spacing: 0.08em;
  font-size: 0.78rem;
  background: var(--np-panel-2);
  color: var(--np-ice);
  border: 1px solid var(--np-crt);
  border-radius: 3px;
  transition: border-color 0.15s ease, color 0.15s ease, background 0.15s ease, box-shadow 0.15s ease;
}
div[data-testid="stButton"] button:hover,
div[data-testid="stDownloadButton"] button:hover,
div[data-testid="stFileUploader"] button:hover {
  border-color: var(--np-crt);
  color: var(--np-crt);
  box-shadow: var(--np-crt-glow);
}
div[data-testid="stButton"] button:disabled,
div[data-testid="stDownloadButton"] button:disabled {
  opacity: 0.4;
}
div[data-testid="stButton"] button[kind="primary"] {
  background: var(--np-orange);
  border-color: var(--np-orange);
  color: #0A0E17;
  font-weight: 700;
}
div[data-testid="stButton"] button[kind="primary"]:hover {
  background: #FF5236;
  border-color: #FF5236;
  color: #0A0E17;
}
div[data-testid="stButton"] button p,
div[data-testid="stDownloadButton"] button p { color: inherit; }

/* ---------- 输入控件：暗底 + 琥珀 focus ---------- */
div[data-testid="stTextInput"] input,
div[data-testid="stTextArea"] textarea,
div[data-testid="stNumberInput"] input,
div[data-testid="stChatInput"] textarea {
  background: var(--np-bg-2);
  border: 1px solid var(--np-crt);
  border-radius: 3px;
  color: var(--np-ice);
  font-family: var(--np-mono);
}
div[data-testid="stTextInput"]:focus-within input,
div[data-testid="stTextArea"]:focus-within textarea,
div[data-testid="stChatInput"]:focus-within textarea {
  border-color: var(--np-crt);
  box-shadow: var(--np-crt-glow);
}
div[data-testid="stSelectbox"] div[data-baseweb="select"] > div {
  background: var(--np-bg-2);
  border-color: var(--np-crt);
  color: var(--np-ice);
  font-family: var(--np-mono);
}
div[data-testid="stFileUploader"] section {
  background: var(--np-bg-2);
  border: 1px dashed var(--np-crt);
  border-radius: 3px;
}
div[data-testid="stCheckbox"] label,
div[data-testid="stRadio"] label,
div[data-testid="stSlider"] label {
  font-family: var(--np-mono);
}
div[data-testid="stSlider"] [role="slider"] { background: var(--np-amber); }

/* ---------- 指标：遥测读数 ---------- */
div[data-testid="stMetric"] {
  background: var(--np-panel);
  border: 1px solid var(--np-crt);
  border-top: 2px solid var(--np-crt);
  border-radius: 3px;
  padding: 10px 14px;
  box-shadow: var(--np-crt-glow);
}
div[data-testid="stMetricLabel"] {
  font-family: var(--np-mono);
  text-transform: uppercase;
  letter-spacing: 0.1em;
}
div[data-testid="stMetricLabel"] p { color: var(--np-muted); font-size: 0.72rem; }
div[data-testid="stMetricValue"] { font-family: var(--np-mono); }
div[data-testid="stMetricValue"] div { color: var(--np-amber); }

/* ---------- 选项卡：HUD 页签 ---------- */
div[data-testid="stTabs"] [data-baseweb="tab-list"] {
  border-bottom: 1px solid var(--np-crt);
  gap: 4px;
}
div[data-testid="stTabs"] [data-baseweb="tab"] {
  font-family: var(--np-mono);
  text-transform: uppercase;
  letter-spacing: 0.08em;
  background: transparent;
  color: var(--np-muted);
  border-radius: 3px 3px 0 0;
}
div[data-testid="stTabs"] [data-baseweb="tab"][aria-selected="true"] {
  background: var(--np-panel-2);
  color: var(--np-amber);
}
div[data-testid="stTabs"] [data-baseweb="tab-highlight"] { background: var(--np-orange); }

/* ---------- 折叠面板 / 提示 / 对话 / 状态 ---------- */
div[data-testid="stExpander"] {
  background: var(--np-panel);
  border: 1px solid var(--np-crt);
  border-radius: 4px;
  box-shadow: var(--np-crt-glow);
}
div[data-testid="stExpander"] summary { font-family: var(--np-mono); }
div[data-testid="stExpander"] summary:hover { color: var(--np-amber); }
div[data-testid="stAlert"] {
  background: var(--np-panel-2);
  border: 1px solid var(--np-crt);
  border-radius: 4px;
  box-shadow: var(--np-crt-glow);
}
div[data-testid="stChatMessage"] {
  background: var(--np-panel);
  border: 1px solid var(--np-crt);
  border-radius: 4px;
  box-shadow: var(--np-crt-glow);
}
div[data-testid="stStatus"] {
  background: var(--np-panel);
  border: 1px solid var(--np-crt);
  border-radius: 4px;
  box-shadow: var(--np-crt-glow);
}
div[data-testid="stCaptionContainer"], .stCaption {
  font-family: var(--np-mono);
}
div[data-testid="stCaptionContainer"] p, .stCaption p { color: var(--np-muted); }

/* ---------- 代码块 ---------- */
pre, code { font-family: var(--np-mono); }
div[data-testid="stCode"], pre {
  background: #070B14 !important;
  border: 1px solid var(--np-crt);
  border-radius: 3px;
}

/* ---------- 滚动条 ---------- */
::-webkit-scrollbar { width: 10px; height: 10px; }
::-webkit-scrollbar-track { background: var(--np-bg-2); }
::-webkit-scrollbar-thumb {
  background: #22314D;
  border-radius: 5px;
  border: 2px solid var(--np-bg-2);
}
::-webkit-scrollbar-thumb:hover { background: var(--np-blue); }

/* ==================================================
   自定义组件类（纯展示 HTML）
   ================================================== */

/* 任务头部 */
.np-masthead {
  border-bottom: 1px solid var(--np-line);
  padding: 4px 0 14px;
  margin-bottom: 12px;
}
.np-mast-title {
  font-family: var(--np-mono);
  font-size: 1.9rem;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: var(--np-ice);
}
.np-mast-tag {
  font-size: 0.72rem;
  color: #0A0E17;
  background: var(--np-orange);
  padding: 3px 9px;
  border-radius: 2px;
  vertical-align: middle;
  letter-spacing: 0.22em;
  margin-left: 12px;
}
.np-mast-sub {
  font-family: var(--np-mono);
  color: var(--np-muted);
  font-size: 0.72rem;
  letter-spacing: 0.28em;
  text-transform: uppercase;
  margin-top: 5px;
}

/* 遥测条 */
.np-telemetry {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin: 10px 0 4px;
}
.np-tel-item {
  background: var(--np-panel);
  border: 1px solid var(--np-crt);
  border-left: 3px solid var(--np-crt);
  border-radius: 3px;
  padding: 7px 12px;
  min-width: 118px;
  box-shadow: var(--np-crt-glow);
}
.np-tel-item.off {
  border-color: var(--np-orange);
  box-shadow: var(--np-orange-glow);
}
.np-tel-label {
  display: block;
  font-family: var(--np-mono);
  font-size: 0.6rem;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--np-muted);
}
.np-tel-value {
  display: block;
  font-family: var(--np-mono);
  font-size: 0.92rem;
  margin-top: 2px;
}
.np-tel-value.ok { color: var(--np-amber); }
.np-tel-value.warn { color: var(--np-orange); }
.np-tel-value.off { color: var(--np-muted); }

/* 像素钟（最后更新读数） */
.np-pixel-clock {
  background: var(--np-panel);
  border: 1px solid var(--np-crt);
  border-radius: 3px;
  padding: 10px 14px 8px;
  box-shadow: var(--np-crt-glow);
}
.np-pixel-label {
  font-family: var(--np-mono);
  text-transform: uppercase;
  letter-spacing: 0.1em;
  color: var(--np-muted);
  font-size: 0.72rem;
}
.np-pixel-value {
  font-family: "VT323", var(--np-mono);
  font-size: 2rem;
  line-height: 1.15;
  letter-spacing: 0.06em;
  color: var(--np-crt);
  text-shadow: 0 0 6px rgba(191, 255, 0, 0.55), 0 0 18px rgba(191, 255, 0, 0.25);
  white-space: nowrap;
}

/* 编号区段头 */
.np-deck {
  display: flex;
  align-items: baseline;
  gap: 10px;
  border-bottom: 1px solid var(--np-line);
  padding-bottom: 8px;
  margin: 26px 0 12px;
}
.np-deck-num { font-family: var(--np-mono); color: var(--np-orange); font-weight: 700; }
.np-deck-sep { font-family: var(--np-mono); color: var(--np-blue); }
.np-deck-zh {
  font-family: var(--np-mono);
  font-size: 1.12rem;
  font-weight: 700;
  letter-spacing: 0.1em;
  color: var(--np-ice);
}
.np-deck-en {
  font-family: var(--np-mono);
  color: var(--np-muted);
  font-size: 0.7rem;
  letter-spacing: 0.25em;
  text-transform: uppercase;
}
.np-deck-sub {
  font-family: var(--np-mono);
  color: var(--np-muted);
  font-size: 0.74rem;
  margin: -6px 0 12px;
}

/* 侧边栏模块标签 */
.np-module {
  font-family: var(--np-mono);
  font-size: 0.78rem;
  font-weight: 700;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--np-ice);
  border-left: 3px solid var(--np-orange);
  padding-left: 8px;
  margin: 20px 0 10px;
}

/* 文档标题（文档甲板内） */
.np-doc-title {
  font-family: var(--np-mono);
  font-size: 1.02rem;
  letter-spacing: 0.06em;
  color: var(--np-amber);
  margin-bottom: 4px;
}

/* 状态芯片 */
.np-chip {
  display: inline-block;
  font-family: var(--np-mono);
  font-size: 0.62rem;
  letter-spacing: 0.14em;
  padding: 1px 7px;
  border-radius: 2px;
  border: 1px solid currentColor;
  vertical-align: middle;
}
.np-chip-ok { color: var(--np-amber); }
.np-chip-warn { color: var(--np-orange); }
.np-chip-off { color: var(--np-muted); }
"""


def inject_theme() -> None:
    """注入 NASA 朋克全局 CSS（页面顶部调用一次）。"""
    st.markdown(f"<style>{NASA_PUNK_CSS}</style>", unsafe_allow_html=True)


def deck_header(dg: Any, num: str, zh: str, en: str, sub: str = "") -> None:
    """编号区段头，如 `01 // 文档甲板 DOCUMENT DECK`。仅展示，无交互。"""
    html = (
        f"<div class='np-deck'>"
        f"<span class='np-deck-num'>{escape(num)}</span>"
        f"<span class='np-deck-sep'>//</span>"
        f"<span class='np-deck-zh'>{escape(zh)}</span>"
        f"<span class='np-deck-en'>{escape(en)}</span>"
        f"</div>"
    )
    if sub:
        html += f"<div class='np-deck-sub'>{escape(sub)}</div>"
    dg.markdown(html, unsafe_allow_html=True)


def module_label(dg: Any, text: str) -> None:
    """侧边栏模块小标签（替换 st.sidebar.title）。"""
    dg.markdown(f"<div class='np-module'>{escape(text)}</div>", unsafe_allow_html=True)


def status_chip(text: str, state: str = "ok") -> str:
    """状态芯片 HTML 片段：state 为 ok（琥珀）/ warn（橙）/ off（灰）。"""
    return f"<span class='np-chip np-chip-{state}'>{escape(text)}</span>"


def pixel_clock(dg: Any, label: str, value: str) -> None:
    """像素钟读数面板（VT323 点阵字体 + CRT 辉光）。仅展示，无交互。"""
    dg.markdown(
        f"<div class='np-pixel-clock'>"
        f"<span class='np-pixel-label'>{escape(label)}</span>"
        f"<div class='np-pixel-value'>{escape(value)}</div>"
        f"</div>",
        unsafe_allow_html=True,
    )


def telemetry_strip(dg: Any, items: Iterable[Tuple[str, str, str]]) -> None:
    """顶部遥测条。items 为 (标签, 值, 状态) 三元组，状态取 ok/warn/off。纯展示。"""
    cells = "".join(
        f"<div class='np-tel-item {escape(state)}'>"
        f"<span class='np-tel-label'>{escape(label)}</span>"
        f"<span class='np-tel-value {escape(state)}'>{escape(value)}</span>"
        f"</div>"
        for label, value, state in items
    )
    dg.markdown(f"<div class='np-telemetry'>{cells}</div>", unsafe_allow_html=True)
