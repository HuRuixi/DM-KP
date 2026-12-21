---
title: 文件 I/O 与外部工具
kind: spec
protected: false
module: 文件 I/O 与外部工具
sources:
- src/writing_assistant/docx_io.py
- src/writing_assistant/search_tool.py
---

# spec：文件 I/O 与外部工具

## 模块概述
- 文件 `src/writing_assistant/docx_io.py` 提供 .docx 读写能力，`src/writing_assistant/search_tool.py` 提供基于 DuckDuckGo 的联网搜索。
- 两个模块均以类封装静态/实例方法，供写作助手 Agent 调用。

## DocxIO 接口约定（`src/writing_assistant/docx_io.py`）

| 方法 | 签名 | 返回 | 说明 |
|------|------|------|------|
| `read_docx` | `read_docx(source: Union[str, Path, bytes, BytesIO]) -> str` | `str` | 读取 .docx 返回纯文本，段落以换行分隔；过滤尾部空段落，保留中间空行 |
| `write_docx` | `write_docx(text: str, output_path: Union[str, Path]) -> None` | `None` | 将文本写入 .docx，按连续空行分段 |
| `to_bytes` | `to_bytes(text: str) -> bytes` | `bytes` | 将文本转换为 .docx 字节流，用于 Streamlit 下载 |
| `paragraphs` | `paragraphs(text: str) -> List[str]` | `List[str]` | 按空行切分段落，段落内部单换行合并为空格 |

**关键约束**
- `read_docx` 输入 `source` 类型必须为 `str` / `Path` / `bytes` / `BytesIO`，否则抛出 `TypeError` 并提示不支持的类型。
- 写入时若文本为空（`text.strip()` 为空），`paragraphs` 返回空列表，不会生成空段落。
- `to_bytes` 保存后需 `bio.seek(0)` 再返回字节流。

## WebSearchTool 接口约定（`src/writing_assistant/search_tool.py`）

| 方法 | 签名 | 返回 | 说明 |
|------|------|------|------|
| `__init__` | `__init__(self, max_results: int = 5)` | `None` | 设置每次搜索的最大结果数 |
| `search` | `search(self, query: str) -> List[Dict[str, str]]` | `List[Dict[str, str]]` | 执行单次搜索，返回 `{title, body, href}` 字典列表 |
| `search_multiple` | `search_multiple(self, queries: List[str]) -> Dict[str, List[Dict[str, str]]]` | `Dict[str, List[Dict[str, str]]]` | 对多个查询并发搜索，按查询词分组返回 |
| `format_results` | `format_results(results: List[Dict[str, str]]) -> str` | `str` | 将结果格式化为带编号的文本，供 LLM 使用 |

**关键约束**
- `search` 内部使用 `ddgs.DDGS`，依赖包名 `ddgs`（延迟导入）。
- 搜索异常（网络错误等）时返回单元素列表：`[{"title": "搜索异常", "body": str(e), "href": ""}]`，不中断 Agent 流程。
- `search_multiple` 使用 `ThreadPoolExecutor`，最大并发数 `min(len(queries), 8)`；空查询列表返回空字典。
- `format_results` 固定输出格式：
  - `[序号] 标题`
  - 摘要正文（缩进 4 空格）
  - `链接：URL`（若存在 href）
  - 空结果输出 `（未获取到搜索结果）`

## 命名与代码风格约定
- 类名：`PascalCase`（`DocxIO`、`WebSearchTool`）。
- 方法名：小写蛇形（`read_docx`、`search_multiple`、`format_results`）。
- 所有公开方法均显式标注类型注解，返回值类型也在签名中给出。
- 使用 `@staticmethod` 标记不依赖实例状态的方法（`DocxIO` 全部方法）。
- 模块/方法使用三引号 docstring，说明用途和关键行为（如“段落之间用换行分隔”）。
- 导入风格：标准库（`io`、`pathlib`、`typing`）置前，第三方（`docx`、`ddgs`）按需延迟导入（仅在使用时 import）。

## 业务逻辑约束
- .docx 写入分段规则：以 `"\n\n"` 为段落分隔符；段落内单个换行会被替换为空格，避免 docx 中出现额外空行。
- .docx 读取时保留中间空行以维持段落结构，但移除尾部空段落。
- 搜索工具明确不抛异常，异常以假结果条目的形式传递错误信息，保证上层 Agent 可继续执行。
- `search_multiple` 并发数上限为 8，防止请求过量。
