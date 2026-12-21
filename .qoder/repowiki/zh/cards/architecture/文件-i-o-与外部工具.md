---
title: 文件 I/O 与外部工具
kind: architecture
protected: false
module: 文件 I/O 与外部工具
sources:
- src/writing_assistant/docx_io.py
- src/writing_assistant/search_tool.py
---

# 文件 I/O 与外部工具模块架构

## 模块概览
| 文件路径 | 职责 | 对外类 |
|---|---|---|
| `src/writing_assistant/docx_io.py` | 提供 .docx 文件的读取、写入及字节流转换，统一文本分段约定 | `DocxIO` |
| `src/writing_assistant/search_tool.py` | 基于 DuckDuckGo 系（ddgs）的免费联网搜索工具，支持多后端降级与并发查询 | `WebSearchTool` |

## 对外接口（`DocxIO`）
| 方法 | 签名 | 说明 |
|---|---|---|
| `read_docx` | `(source: Union[str, Path, bytes, BytesIO]) -> str` | 读取 docx 并返回纯文本，段落间用空行（双换行）分隔；自动丢弃尾部空段落 |
| `write_docx` | `(text: str, output_path: Union[str, Path]) -> None` | 将文本按 `paragraphs()` 分段后写入 docx 文件 |
| `to_bytes` | `(text: str) -> bytes` | 将文本转换为 docx 字节流，用于 Streamlit 下载 |
| `paragraphs` | `(text: str) -> List[str]` | 按双换行切分段落；段落内单换行替换为空格；空文本返回 `[]` |

## 对外接口（`WebSearchTool`）
| 成员 | 说明 |
|---|---|
| `SEARCH_ERROR_TITLE` | 模块级常量，值 `"搜索异常"`，调用方据此识别异常条目而非真实结果 |
| `_BACKEND_CHAIN` | 后端降级链：`["duckduckgo", "yandex", "bing", "brave", "wikipedia"]`，首个返回结果的后端生效 |
| `__init__(max_results=5)` | 设置每次搜索最大结果数 |
| `search(query) -> List[Dict[str, str]]` | 返回结果列表，元素含 `title`、`body`、`href`；异常时返回仅含特殊标题的列表，不抛异常 |
| `search_multiple(queries) -> Dict[str, List[Dict[str, str]]]` | 对多个查询词并发搜索，使用 `ThreadPoolExecutor`，最大并发为 `min(len(queries), 8)` |
| `format_results(results) -> str` | 静态方法，将结果格式化为编号文本，便于 LLM 使用；空结果返回 `"（未获取到搜索结果）"` |

## 关键设计决策
- **段落分隔对称约定**：`read_docx` 与 `write_docx`/`to_bytes` 均使用双换行作为段落边界，保证上传再下载后相邻段落不合并；段落内部单换行会被清洗为空格。
  - 依据：`DocxIO.read_docx` 的 docstring 及 `paragraphs()` 实现。
- **搜索异常不抛出**：`WebSearchTool.search` 捕获所有异常，返回 `[{"title": SEARCH_ERROR_TITLE, "body": str(e), "href": ""}]`，调用方必须检查标题。
  - 依据：`search_tool.py` 第 21-26 行。
- **后端降级链**：默认优先使用 `ddgs` 包的 `backend` 参数逐个尝试；若 `ddgs` 未安装，则回退到 `duckduckgo_search` 包的默认后端。
  - 依据：`_search_with_chain` 实现。
- **并发查询限流**：`search_multiple` 的并发数上限为 8，避免因查询过多导致资源压力。

## 依赖关系
| 依赖 | 用途 | 使用位置 |
|---|---|---|
| `python-docx`（`docx`） | 读写 .docx 文件 | `docx_io.py` 全部方法 |
| `ddgs`（可选） | 主搜索后端，支持多搜索引擎 | `_search_with_chain` |
| `duckduckgo_search`（回退，可选） | `ddgs` 缺失时的默认搜索后端 | `_search_with_chain` 的 `ImportError` 分支 |

## 交互约定
- `DocxIO` 与 `WebSearchTool` 相互独立，无直接调用关系，属同一模块集合但职责分离。
- `WebSearchTool.format_results` 输出格式固定为 `[序号] 标题`、`    正文`、`    链接：URL`，供上层 LLM 调用方直接拼接上下文。
