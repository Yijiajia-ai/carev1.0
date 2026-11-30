"""可选的大模型生成层：OpenAI 兼容协议。"""

from .client import chat, is_enabled

__all__ = ["chat", "is_enabled"]
