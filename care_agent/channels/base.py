"""交互层基类。

PDF 交互层三个端：护理师端（企业微信/机构后台/小程序）、家属端（小程序/公众号）、
老人端（后期语音音箱、床头屏、一键呼叫）。

统一设计：
1. 各端只负责"把消息变成标准请求"和"把结构化回答渲染成端上可读的形式"；
2. 权限、意图、路由全部在编排层，端上不做任何业务判断 ——
   否则权限校验会出现多处实现，迟早被绕过。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from ..schemas.common import PermissionScope, Role
from ..security.rbac import build_scope


@dataclass
class InboundMessage:
    """各端消息统一结构。"""

    channel: str                 # wecom / backend / miniprogram / mp / speaker / bedhead
    user_id: str                 # 端上身份
    text: str = ""
    elder_id: Optional[str] = None
    role: Optional[Role] = None  # 可从登录态解析，也可由适配器写死
    meta: Dict[str, Any] = field(default_factory=dict)


class Channel(ABC):
    """端适配器。"""

    name: str = "base"
    role: Role = Role.CAREGIVER

    def to_scope(self, msg: InboundMessage) -> PermissionScope:
        """由消息构造权限上下文。

        HTTP 入口已通过 JWT + 三表联查注入 allowed_elders / allowed_areas；
        demo 与渠道适配器未注入时，仍沿用 build_scope 的默认授权。
        """
        role = msg.role or self.role
        return build_scope(
            msg.user_id,
            role,
            allowed_elders=msg.meta.get("allowed_elders"),
            allowed_areas=msg.meta.get("allowed_areas"),
        )

    def render(self, answer: Dict[str, Any]) -> Dict[str, Any]:
        """把结构化回答渲染成端上格式。默认返回通用结构。"""
        return {
            "text": answer.get("text", ""),
            "sources": answer.get("sources", []),
            "data_as_of": answer.get("data_as_of"),
            "buttons": answer.get("buttons", []),
            "need_human": answer.get("need_human", False),
            "review_ticket_id": answer.get("review_ticket_id"),
        }

    @abstractmethod
    def supports(self, feature: str) -> bool:
        """端能力探测：是否支持富文本/按钮/语音播报。"""
        raise NotImplementedError


class RichChannel(Channel):
    """支持卡片/按钮的端（小程序、机构后台）。"""

    def supports(self, feature: str) -> bool:
        return feature in {"cards", "buttons", "sources", "tables"}

    def render(self, answer: Dict[str, Any]) -> Dict[str, Any]:
        base = super().render(answer)
        base["type"] = "card"
        return base


class TextChannel(Channel):
    """纯文本端（企业微信文本消息、短信）。按钮降级为文字提示。"""

    def supports(self, feature: str) -> bool:
        return feature in {"text", "sources"}

    def render(self, answer: Dict[str, Any]) -> Dict[str, Any]:
        base = super().render(answer)
        if base["buttons"]:
            hints = "\n".join(f"- {b['text']}" for b in base["buttons"])
            base["text"] = f"{base['text']}\n\n可办理：\n{hints}"
        base["type"] = "text"
        return base


class ChannelRouter:
    """按 channel 名分发到具体适配器。"""

    def __init__(self) -> None:
        self._channels: Dict[str, Channel] = {}

    def register(self, channel: Channel) -> None:
        self._channels[channel.name] = channel

    def get(self, name: str) -> Optional[Channel]:
        return self._channels.get(name)

    def list_names(self) -> list[str]:
        return sorted(self._channels)
