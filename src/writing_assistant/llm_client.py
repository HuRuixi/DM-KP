"""DeepSeek / OpenAI 兼容 LLM 客户端封装。"""

import json
import os
from typing import Any, Dict, Iterator, List, Optional, Type, TypeVar, get_args

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, ValidationError

# 加载 .env 中的环境变量
load_dotenv()

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """LLM 调用失败（网络/API/限流等）。错误通道与生成文本通道分离，
    杜绝错误信息混入成文。"""


class DeepSeekClient:
    """基于 OpenAI SDK 的 DeepSeek API 客户端。

    支持普通聊天补全与结构化 JSON 输出（通过 response_format 或提示词约束）。
    """

    def __init__(
        self,
        model_id: Optional[str] = None,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: Optional[int] = None,
    ):
        self.model_id = model_id or os.getenv("LLM_MODEL_ID", "deepseek-v4-flash")
        self.base_url = base_url or os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
        self.api_key = api_key or os.getenv("LLM_API_KEY", "")
        self.timeout = timeout or int(os.getenv("LLM_TIMEOUT", "60"))

        if not self.api_key:
            raise ValueError(
                "未配置 LLM_API_KEY。请在 .env 文件中设置，或传入 api_key 参数。"
            )

        self.client = OpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=self.timeout,
        )

    def chat_completion(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> str:
        """调用聊天补全接口，返回字符串结果。"""
        params: Dict[str, Any] = {
            "model": self.model_id,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            params["max_tokens"] = max_tokens
        if response_format is not None:
            params["response_format"] = response_format

        try:
            response = self.client.chat.completions.create(**params)
            content = response.choices[0].message.content
            return content or ""
        except Exception as e:
            raise LLMError(f"{type(e).__name__}: {e}") from e

    def chat_completion_stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
    ) -> Iterator[str]:
        """流式聊天补全接口，逐块产出文本片段；出错抛出 LLMError。"""
        params: Dict[str, Any] = {
            "model": self.model_id,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens is not None:
            params["max_tokens"] = max_tokens

        try:
            stream = self.client.chat.completions.create(**params)
            for chunk in stream:
                if not getattr(chunk, "choices", None):
                    continue
                delta = chunk.choices[0].delta
                text = getattr(delta, "content", None)
                if text:
                    yield text
        except Exception as e:
            raise LLMError(f"{type(e).__name__}: {e}") from e

    def chat_completion_json(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.4,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """调用 LLM 并强制返回 JSON 字典。

        通过 system prompt 约束输出为合法 JSON，失败时返回包含 error 字段的字典。
        """
        format_instruction = {
            "role": "system",
            "content": "你必须只输出合法 JSON，不要包含 markdown 代码块、解释或其他任何文本。",
        }
        content = self.chat_completion(
            messages=messages + [format_instruction],
            temperature=temperature,
            max_tokens=max_tokens,
        )

        cleaned = self._strip_code_fence(content)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError as e:
            repaired = self._repair_json(cleaned)
            if repaired is not None:
                return repaired
            return {
                "error": f"JSON 解析失败: {str(e)}\n原始输出(截断):\n{content[:500]}",
                "raw": content,
            }

    @staticmethod
    def _repair_json(cleaned: str) -> Optional[Dict[str, Any]]:
        """尝试修复并解析非严格 JSON（如字符串内含未转义换行等控制字符）。

        deepseek-v4-pro 等模型偶尔在 JSON 字符串值中直接输出原始换行符，
        导致标准 json.loads 报 Invalid control character。
        依次尝试：宽松解析（strict=False）→ 截取最外层 JSON 片段后宽松解析。
        全部失败时返回 None。
        """
        candidates = [cleaned]
        start = min(
            (i for i in (cleaned.find("{"), cleaned.find("[")) if i != -1),
            default=-1,
        )
        end = max(cleaned.rfind("}"), cleaned.rfind("]"))
        if start != -1 and end > start:
            candidates.append(cleaned[start : end + 1])
        for candidate in candidates:
            try:
                return json.loads(candidate, strict=False)
            except json.JSONDecodeError:
                continue
        return None

    @staticmethod
    def _strip_code_fence(content: str) -> str:
        """去除可能的 markdown 代码块标记（```json ... ```）。"""
        cleaned = content.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:].strip()
        return cleaned

    def structured_output(
        self,
        messages: List[Dict[str, str]],
        model_class: Type[T],
        temperature: float = 0.4,
        max_tokens: Optional[int] = None,
    ) -> T:
        """调用 LLM 并将输出解析为指定 Pydantic 模型。

        通过提示词注入 JSON Schema 约束输出。
        失败处理：LLM 调用/JSON 解析失败时抛出 RuntimeError；
        个别字段校验失败时逐字段剔除容错，尽量保留有效内容；
        绝不静默返回空模型。
        """
        schema = model_class.model_json_schema()
        schema_instruction = {
            "role": "system",
            "content": (
                f"你必须只输出符合以下 JSON Schema 的合法 JSON，不要包含任何额外文本。\n"
                f"```json\n{json.dumps(schema, ensure_ascii=False, indent=2)}\n```"
            ),
        }
        data = self.chat_completion_json(
            messages=messages + [schema_instruction],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        if "error" in data:
            raise RuntimeError(f"LLM 结构化输出失败：{data['error']}")
        if not isinstance(data, dict):
            raise RuntimeError(
                f"LLM 输出不是 {model_class.__name__} 所需的 JSON 对象：{str(data)[:200]}"
            )
        try:
            return model_class(**data)
        except ValidationError as e:
            salvaged = self._salvage_fields(data, model_class)
            if salvaged is None:
                raise RuntimeError(
                    f"LLM 输出不符合 {model_class.__name__} 结构：{e}"
                ) from e
            return salvaged

    @staticmethod
    def _salvage_fields(data: Any, model_class: Type[T]) -> Optional[T]:
        """逐字段剔除无法通过校验的数据，尽量保留有效内容；无法挽救时返回 None。"""
        if not isinstance(data, dict):
            return None
        cleaned: Dict[str, Any] = {}
        for name, field in model_class.model_fields.items():
            if name not in data:
                continue
            value = data[name]
            try:
                model_class(**{name: value})
                cleaned[name] = value
                continue
            except ValidationError:
                pass
            # 嵌套模型列表字段：逐元素保留能通过校验的项（元素内部同样逐字段容错）
            args = get_args(field.annotation)
            item_cls = args[0] if args else None
            if (
                isinstance(value, list)
                and isinstance(item_cls, type)
                and issubclass(item_cls, BaseModel)
            ):
                good_items: List[Any] = []
                for item in value:
                    if not isinstance(item, dict):
                        continue
                    try:
                        good_items.append(item_cls(**item))
                    except ValidationError:
                        salvaged_item = DeepSeekClient._salvage_fields(item, item_cls)
                        if salvaged_item is not None:
                            good_items.append(salvaged_item)
                cleaned[name] = good_items
        try:
            return model_class(**cleaned)
        except ValidationError:
            return None
