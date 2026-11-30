"""OpenAI 兼容的 LLM 生成客户端（可选依赖：requests）。

未配置 api_key 时 is_enabled() 返回 False，调用方自动回退模板回答，
保证零配置环境下主链路照常工作。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import requests

from ..config import settings


def is_enabled() -> bool:
    cfg = settings.llm
    return bool(cfg.base_url.strip() and cfg.api_key.strip() and cfg.model.strip())


def chat(messages: List[Dict[str, str]], temperature: Optional[float] = None,
         max_tokens: Optional[int] = None) -> Optional[str]:
    """调用 {base_url}/chat/completions；失败返回 None，由调用方回退。"""
    if not is_enabled():
        return None
    cfg = settings.llm
    payload: Dict[str, Any] = {
        "model": cfg.model,
        "messages": messages,
        "temperature": cfg.temperature if temperature is None else temperature,
        "stream": False,
    }
    if max_tokens:
        payload["max_tokens"] = max_tokens
    try:
        resp = requests.post(
            cfg.base_url.rstrip("/") + "/chat/completions",
            json=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + cfg.api_key,
            },
            timeout=cfg.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        return str(data["choices"][0]["message"]["content"]).strip()
    except Exception:
        return None


__all__ = ["chat", "is_enabled"]
