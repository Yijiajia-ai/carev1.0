"""交互层网关：所有端的统一入口。

    [企业微信 / 后台 / 小程序 / 公众号 / 音箱 / 床头屏]
                        ↓ InboundMessage
                    ChannelGateway
                        ↓ 统一请求
                    Orchestrator
                        ↓ 结构化回答
                    端上渲染
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from ..orchestration import orchestrator
from .base import Channel, ChannelRouter, InboundMessage
from .caregiver import BackendChannel, CaregiverMiniProgramChannel, WecomChannel
from .elder import BedheadScreenChannel, ElderChannel, SpeakerChannel
from .family import FamilyMiniProgramChannel, FamilyOfficialAccountChannel


class ChannelGateway:
    """把各端消息送进编排层，再把结果渲染回端上。不做任何业务判断。"""

    def __init__(self) -> None:
        self.router = ChannelRouter()
        for ch in (
            WecomChannel(), BackendChannel(), CaregiverMiniProgramChannel(),
            FamilyMiniProgramChannel(), FamilyOfficialAccountChannel(),
            ElderChannel(), SpeakerChannel(), BedheadScreenChannel(),
        ):
            self.router.register(ch)

    def channel(self, name: str) -> Optional[Channel]:
        return self.router.get(name)

    def handle(self, msg: InboundMessage) -> Dict[str, Any]:
        channel = self.router.get(msg.channel)
        if channel is None:
            return {"error": f"未知渠道 {msg.channel}", "text": ""}

        scope = channel.to_scope(msg)
        result = orchestrator.handle(
            query=msg.text,
            scope=scope,
            elder_id=msg.elder_id,
            channel=msg.channel,
        )
        rendered = channel.render(result["answer"])
        rendered["trace_id"] = result["trace_id"]
        rendered["trace"] = [t["node"] for t in result["trace"]]
        return rendered


gateway = ChannelGateway()

__all__ = [
    "Channel", "ChannelRouter", "InboundMessage", "ChannelGateway", "gateway",
    "WecomChannel", "BackendChannel", "CaregiverMiniProgramChannel",
    "FamilyMiniProgramChannel", "FamilyOfficialAccountChannel",
    "ElderChannel", "SpeakerChannel", "BedheadScreenChannel",
]
