---
title: 技术栈
kind: tech-stack
protected: false
sources:
- requirements.txt
---

# 技术栈卡片：requirements.txt

## 运行时要求
- 基于 Python 的依赖管理文件（`requirements.txt`），需使用 Python 环境运行。
- 未在文件中声明 Python 版本下限，实际版本需满足各依赖库的系统要求。

## 依赖清单（依据 `requirements.txt`）

| 依赖库 | 版本约束 | 用途说明 |
|--------|----------|----------|
| `openai` | `>=1.0` | OpenAI API 客户端，用于访问 GPT 等模型接口 |
| `streamlit` | `>=1.30` | Web 应用框架，用于构建交互式界面 |
| `python-dotenv` | 未指定 | 加载 `.env` 环境变量 |
| `pydantic` | 未指定 | 数据校验与设置管理 |
| `python-docx` | 未指定 | 读写 Word `.docx` 文档 |
| `duckduckgo-search` | 未指定 | DuckDuckGo 搜索接口封装 |

## 项目性质推断
- 包含 `streamlit` + `openai` + `duckduckgo-search`，推测为 LLM 驱动的 Web 应用，可能集成搜索增强能力。
- 使用 `python-docx` 支持文档处理，`pydantic` 用于结构化数据校验。

## 安装方式
```bash
pip install -r requirements.txt
```
