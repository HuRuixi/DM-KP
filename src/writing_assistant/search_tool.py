"""联网搜索工具，基于 DuckDuckGo 为写作提供现实原型与硬核知识。"""

from typing import Dict, List

# 搜索异常时的特殊条目标题（跨模块统一引用，调用方据此识别异常而非真实结果）
SEARCH_ERROR_TITLE = "搜索异常"


class WebSearchTool:
    """使用 DuckDuckGo 系（ddgs）进行免费联网搜索的工具。"""

    # ddgs 后端降级链：按序尝试，首个返回结果的后端生效
    _BACKEND_CHAIN = ["duckduckgo", "yandex", "bing", "brave", "wikipedia"]

    def __init__(self, max_results: int = 5):
        self.max_results = max_results

    def search(self, query: str) -> List[Dict[str, str]]:
        """执行搜索，返回结果列表（标题、摘要、链接）。

        网络异常或全部后端不可用时，返回 title 为「搜索异常」的特殊条目，
        不抛异常——调用方需检查。
        """
        try:
            results = self._search_with_chain(query)
            return [
                {
                    "title": r.get("title", ""),
                    "body": r.get("body", ""),
                    "href": r.get("href", ""),
                }
                for r in results
            ]
        except Exception as e:
            return [{"title": SEARCH_ERROR_TITLE, "body": str(e), "href": ""}]

    def _search_with_chain(self, query: str):
        """优先 ddgs 后端降级链；无 ddgs 包时回退 duckduckgo_search 默认后端。"""
        try:
            from ddgs import DDGS as _DDGS

            last_err: Exception = RuntimeError("所有搜索后端均不可用")
            with _DDGS() as ddgs:
                for backend in self._BACKEND_CHAIN:
                    try:
                        results = ddgs.text(query, max_results=self.max_results, backend=backend)
                        if results:
                            return results
                    except Exception as e:
                        last_err = e
                        continue
            raise last_err
        except ImportError:
            from duckduckgo_search import DDGS as _LegacyDDGS

            with _LegacyDDGS() as ddgs:
                return ddgs.text(query, max_results=self.max_results)

    def search_multiple(self, queries: List[str]) -> Dict[str, List[Dict[str, str]]]:
        """对多个查询词并发搜索，按查询词分组返回结果。"""
        if not queries:
            return {}
        from concurrent.futures import ThreadPoolExecutor

        max_workers = min(len(queries), 8)
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            results = list(executor.map(self.search, queries))
        return dict(zip(queries, results))

    @staticmethod
    def format_results(results: List[Dict[str, str]]) -> str:
        """将搜索结果格式化为文本，便于 LLM 使用。"""
        if not results:
            return "（未获取到搜索结果）"
        lines = []
        for i, r in enumerate(results, 1):
            lines.append(f"[{i}] {r.get('title', '')}")
            lines.append(f"    {r.get('body', '')}")
            if r.get("href"):
                lines.append(f"    链接：{r['href']}")
        return "\n".join(lines)
