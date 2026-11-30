"""老人端：后期扩展语音音箱、床头屏、一键呼叫（PDF 原文标注为"后期可扩展"）。

阶段说明：第一阶段不做老人端，这里只保留适配位，
保证后续接入时不改动编排层 —— 接口形状先定下来。
"""

from __future__ import annotations

from typing import Any, Dict

from ..schemas.common import Role
from .base import Channel, InboundMessage, TextChannel


class ElderChannel(Channel):
    """老人端通用适配：本人活动查询、本人报名、本人签到。"""

    name = "elder"
    role = Role.ELDER

    def supports(self, feature: str) -> bool:
        return feature in {"voice", "text", "large_font"}

    def render(self, answer: Dict[str, Any]) -> Dict[str, Any]:
        base = super().render(answer)
        base["text"] = _to_elder_text(base["text"])
        base["speak"] = base["text"]          # 语音端直接播报
        base["font_scale"] = 1.4              # 大字号
        return base

    def to_scope(self, msg: InboundMessage):
        # 老人端 user_id 即 elder_id，只能访问本人
        scope = super().to_scope(msg)
        scope.allowed_elders = [msg.user_id]
        return scope


class SpeakerChannel(ElderChannel):
    """语音音箱：只播报短句，不播报来源长文。"""

    name = "speaker"

    def render(self, answer: Dict[str, Any]) -> Dict[str, Any]:
        base = super().render(answer)
        base["speak"] = base["text"].split("\n\n")[0][:120]
        base.pop("sources", None)
        return base


class BedheadScreenChannel(ElderChannel):
    """床头屏：大字号卡片，支持一键呼叫护理站。"""

    name = "bedhead"

    def render(self, answer: Dict[str, Any]) -> Dict[str, Any]:
        base = super().render(answer)
        base.pop("buttons", None)      # 床头屏只保留一个硬件动作，避免误触报名
        base["actions"] = [{"text": "呼叫护理站", "action": "call_station"}]
        return base


class EmergencyCallChannel(TextChannel):
    """一键呼叫：不走智能体，直连护理站（PDF 里它是硬件能力，不是对话能力）。

    保留此适配器是为了让编排层能识别"紧急事件"入口并跳过意图识别。
    """

    name = "emergency_call"
    role = Role.ELDER

    def supports(self, feature: str) -> bool:
        return feature in {"text", "alarm"}


def _to_elder_text(text: str) -> str:
    """老人端措辞简化：去掉技术标记与工单号，句子变短。"""
    import re

    text = text.replace("（需护理师复核，智能体不下诊断）", "")
    text = re.sub(r"已转人工确认（工单 [^）]+）：", "已转护理师确认：", text)
    text = text.replace("请等待caregiver处理，", "请稍候，")
    return text.strip()
