"""LLM 生成：OpenAI 兼容的 /chat/completions 客户端。

不绑死某家厂商：vLLM、Ollama、通义、DeepSeek、OpenAI 等都提供该协议，
在 .env 里配 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL 即可。

没配 LLM_BASE_URL 时不做生成，/qa/ask 返回 mode=retrieval_only，
把拼好的上下文交给上层（Agent / 前端）自己去调模型，链路不会断。
"""
from __future__ import annotations

from functools import lru_cache

import httpx

from app.config.logging import get_logger
from app.config.settings import Settings, get_settings

logger = get_logger(__name__)

Message = dict[str, str]


class LLMError(RuntimeError):
    """调用大模型失败。"""


def llm_enabled(settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return bool(settings.LLM_ENABLED and settings.LLM_BASE_URL.strip())


class ChatClient:
    """最小可用的 Chat 客户端：只依赖 httpx，不引入各家 SDK。"""

    def __init__(self, base_url: str, api_key: str = "", model: str = "",
                 temperature: float | None = None, max_tokens: int | None = None,
                 timeout: float | None = None):
        settings = get_settings()
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model or settings.LLM_MODEL
        self.temperature = settings.LLM_TEMPERATURE if temperature is None else temperature
        self.max_tokens = max_tokens or settings.LLM_MAX_TOKENS
        self.timeout = timeout or settings.LLM_TIMEOUT

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}/chat/completions"

    def _payload(self, messages: list[Message], temperature: float | None,
                 max_tokens: int | None) -> dict:
        return {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self.max_tokens,
            "stream": False,
        }

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def chat(self, messages: list[Message], temperature: float | None = None,
             max_tokens: int | None = None) -> str:
        """同步调用，供脚本/离线使用。"""
        try:
            response = httpx.post(
                self.endpoint,
                json=self._payload(messages, temperature, max_tokens),
                headers=self._headers(),
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise LLMError(f"请求大模型失败：{exc}") from exc
        return self._parse(response)

    async def achat(self, messages: list[Message], temperature: float | None = None,
                    max_tokens: int | None = None) -> str:
        """异步调用，供 FastAPI 接口使用（不阻塞事件循环）。"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                response = await client.post(
                    self.endpoint,
                    json=self._payload(messages, temperature, max_tokens),
                    headers=self._headers(),
                )
            except httpx.HTTPError as exc:
                raise LLMError(f"请求大模型失败：{exc}") from exc
        return self._parse(response)

    def _parse(self, response: httpx.Response) -> str:
        if response.status_code >= 400:
            raise LLMError(f"大模型返回 {response.status_code}：{response.text[:300]}")
        try:
            data = response.json()
            return data["choices"][0]["message"]["content"].strip()
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"解析大模型响应失败：{exc} / {response.text[:300]}") from exc


@lru_cache
def get_chat_client() -> ChatClient | None:
    """未配置 LLM_BASE_URL 时返回 None，接口自动降级为只检索。"""
    settings = get_settings()
    if not llm_enabled(settings):
        return None
    return ChatClient(
        base_url=settings.LLM_BASE_URL,
        api_key=settings.LLM_API_KEY,
        model=settings.LLM_MODEL,
    )
