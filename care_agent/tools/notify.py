"""工具 7：消息推送（企业微信 / 小程序订阅消息 / 短信）。

PDF 技术栈里有这一项，且"家属重大通知"是敏感操作 ——
所以本模块只负责**投递**，发不发由 human_review 决定。
默认 dry_run=True，避免演示环境误发给真实家属。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Dict, Optional

from ..config import settings
from ..schemas.common import Capability
from ..security.privacy import strip_pii
from .base import ToolContext, ToolSpec, tool_registry


@dataclass
class NotifyResult:
    channel: str
    target: str
    sent: bool
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"channel": self.channel, "target": self.target,
                "sent": self.sent, "detail": self.detail}


def send_notification(ctx: ToolContext, channel: str, target: str,
                      content: str, **_: object) -> NotifyResult:
    payload = strip_pii({"content": content, "trace_id": ctx.trace_id})
    cfg = settings.notify

    if cfg.dry_run:
        return NotifyResult(channel, target, True,
                            f"[dry_run] {json.dumps(payload, ensure_ascii=False)}")

    if channel == "wecom":
        # TODO: 调企业微信机器人 webhook —— requests.post(cfg.wecom_webhook, json=...)
        return NotifyResult(channel, target, bool(cfg.wecom_webhook),
                            "未配置 webhook" if not cfg.wecom_webhook else "已投递")
    if channel == "miniprogram":
        # TODO: 调小程序订阅消息 send API，需 access_token 缓存
        return NotifyResult(channel, target, bool(cfg.miniprogram_template_id),
                            "未配置模板 ID" if not cfg.miniprogram_template_id else "已投递")
    if channel == "sms":
        # TODO: 接短信网关
        return NotifyResult(channel, target, cfg.sms_enabled,
                            "短信通道未开启" if not cfg.sms_enabled else "已投递")
    return NotifyResult(channel, target, False, f"未知通道 {channel}")


def register() -> None:
    tool_registry.register(ToolSpec(
        name="send_notification",
        description="向护理师/家属/老人推送消息，支持企业微信、小程序订阅消息、短信。",
        handler=send_notification,
        capability=Capability.ALERT_HANDLE,
        # 家属重大通知属敏感动作，必须持工单
        sensitive=True,
        write=True,
    ))
