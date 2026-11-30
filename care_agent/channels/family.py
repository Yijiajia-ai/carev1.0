"""家属端：小程序 / 公众号。

关键约束（PDF）：家属只能看"已授权老人"的"活动参与、护理摘要、非敏感健康提示"。
所以家属端在渲染层还会做一次降级：不展示原始数值、不展示异常标记明细。
"""

from __future__ import annotations

from typing import Any, Dict

from ..schemas.common import Role
from .base import RichChannel, TextChannel


class FamilyMiniProgramChannel(RichChannel):
    name = "family_mp"
    role = Role.FAMILY

    def render(self, answer: Dict[str, Any]) -> Dict[str, Any]:
        base = super().render(answer)
        # 家属端不展示异常明细与工单号，只保留结论与来源
        base.pop("review_ticket_id", None)
        base["text"] = _soften(base["text"])
        return base


class FamilyOfficialAccountChannel(TextChannel):
    """公众号：以图文/模板消息推送护理摘要与活动提醒。"""

    name = "family_oa"
    role = Role.FAMILY

    def render(self, answer: Dict[str, Any]) -> Dict[str, Any]:
        base = super().render(answer)
        base["text"] = _soften(base["text"])
        return base


def _soften(text: str) -> str:
    """家属端措辞软化：隐藏内部工单号与角色代码，但不隐藏"已转人工"这件事本身。"""
    import re

    text = re.sub(r"已转人工确认（工单 [^）]+）：", "已转交护理师确认：", text)
    text = text.replace("请等待caregiver处理，", "请稍候，")
    return text.strip()
