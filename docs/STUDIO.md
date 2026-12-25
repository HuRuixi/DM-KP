# 写作助手维护索引

原有写作软件独立维护。跑团使用共享 LLM、Wiki、轨迹、节拍和势力控制能力，跑团专用实体规则放在 src/trpg。不要把资产类型引入写作助手。

| 任务 | 入口 |
|---|---|
| Web 写作工坊 | web/src/pages/studio、web/src/api/studio.ts、server/routers/studio.py |
| Streamlit 写作 | app.py、src/ui/nasa_punk.py |
| LLM、作品和文件 | src/writing_assistant 下的 llm_client.py、work_store.py、memory.py、docx_io.py |
| 创作与审校 | agents.py、collaborative_agents.py、cocreation_agent.py、council_agents.py |
| 知识与推演 | world_wiki.py、world_wiki_agent.py、world_wiki_validators.py、knowledge_graph.py、simulation_agent.py |
| 验证 | tests/test_basic.py 与 tests/test_studio_api.py |

维护写作侧时保持既有 Agent 参数和上下文注入顺序，调整签名同步检查调用方和测试。共用提取函数见 agents.py。规则信号词由 validators.py 维护。导出接口查 writing_assistant 的 __init__.py。作品、风格和密钥不进版本库。

[历史开发记录](history/README.md) 保留重构背景。[平台契约](PLATFORM_SPEC.md) 说明现有 Studio 接口。
