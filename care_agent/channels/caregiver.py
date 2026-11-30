"""护理师端：企业微信 / 机构后台 / 小程序。

护理师是系统的主要使用者，权限最大：
负责区域老人的健康数据、护理记录、活动报名、预警处理。
"""

from __future__ import annotations

from typing import Any, Dict

from ..schemas.common import Role
from .base import Channel, InboundMessage, RichChannel, TextChannel


class WecomChannel(TextChannel):
    """企业微信。护理师主要在企微里工作，消息以文本 + 链接为主。

    接入点：企业微信自建应用回调 → InboundMessage(channel="wecom")。
    """

    name = "wecom"
    role = Role.CAREGIVER

    def render(self, answer: Dict[str, Any]) -> Dict[str, Any]:
        base = super().render(answer)
        # 企微支持 markdown 消息，来源可用引用块呈现
        if base["sources"]:
            refs = "、".join(f"《{s['title']}》" for s in base["sources"][:3])
            base["text"] += f"\n\n> 参考：{refs}"
        return base


class BackendChannel(RichChannel):
    """机构后台（Web）。支持表格、卡片、完整溯源列表。"""

    name = "backend"
    role = Role.CAREGIVER

    def render(self, answer: Dict[str, Any]) -> Dict[str, Any]:
        base = super().render(answer)
        base["actions"] = base.pop("buttons", [])
        return base


class CaregiverMiniProgramChannel(RichChannel):
    """护理师小程序。移动端卡片 + 快捷操作按钮。"""

    name = "caregiver_mp"
    role = Role.CAREGIVER
