"""诊断探针：search/plot 输出全空问题（需 API Key，一次性使用）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(".").resolve() / "src"))

from writing_assistant import DeepSeekClient, ResearchAgent, PlotAgent
from writing_assistant.llm_client import LLMError

client = DeepSeekClient()
print(f"model={client.model_id} base={client.base_url}")

# 1) 原始 chat_completion
try:
    out = client.chat_completion([{"role": "user", "content": "用一句话介绍雾都。"}], temperature=0.5)
    print(f"1) chat_completion 长度={len(out)} 预览={out[:80]!r}")
except Exception as e:
    print(f"1) chat_completion 抛错: {type(e).__name__}: {e}")

# 2) chat_completion_json
try:
    out = client.chat_completion_json(
        [{"role": "user", "content": '输出 JSON：{"a": 1}'}], temperature=0.1
    )
    print(f"2) chat_completion_json 返回={out}")
except Exception as e:
    print(f"2) chat_completion_json 抛错: {type(e).__name__}: {e}")

# 3) structured_output -> PlotOutline
from writing_assistant import PlotOutline
try:
    out = client.structured_output(
        [{"role": "user", "content": "为雾都故事生成一个简单情节纲要。"}],
        PlotOutline,
        temperature=0.5,
    )
    print(f"3) structured_output PlotOutline: direction={out.plot_direction[:60]!r} beats={len(out.scene_beats)}")
except Exception as e:
    print(f"3) structured_output 抛错: {type(e).__name__}: {e}")

# 4) ResearchAgent._extract_queries
try:
    agent = ResearchAgent(client)
    queries = agent._extract_queries("雾都拾荒者林朔在蚀雾中寻找失踪的苏晚。")
    print(f"4) extract_queries={queries}")
except Exception as e:
    print(f"4) extract_queries 抛错: {type(e).__name__}: {e}")

# 5) ResearchAgent.run（mock 掉搜索，排除网络变量）
try:
    agent = ResearchAgent(client)
    agent.search_tool.search_multiple = lambda qs: {q: [] for q in qs}
    brief = agent.run("雾都拾荒者林朔在蚀雾中寻找失踪的苏晚。")
    print(f"5) brief.topic={brief.topic!r} facts={len(brief.facts)} queries={brief.search_queries}")
except Exception as e:
    print(f"5) ResearchAgent.run 抛错: {type(e).__name__}: {e}")

# 6) PlotAgent.run
try:
    from writing_assistant import ResearchBrief
    plot = PlotAgent(client).run("雾都拾荒者林朔在蚀雾中寻找失踪的苏晚。", ResearchBrief(topic="蚀雾"))
    print(f"6) plot.direction={plot.plot_direction[:60]!r} beats={len(plot.scene_beats)}")
except Exception as e:
    print(f"6) PlotAgent.run 抛错: {type(e).__name__}: {e}")
