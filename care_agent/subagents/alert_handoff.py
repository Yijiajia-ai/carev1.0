"""子智能体 3：异常预警转人工。

PDF 能力：识别体征、离床、用药异常并生成工单。
PDF 工具：规则引擎、预警推送、工单创建。

这是四个智能体里**唯一有"主动触发"能力**的：
它可以由定时任务或 IoT 事件唤起，不必等用户提问。
但它的输出永远只是"待确认任务"，绝不包含诊断。
"""

from __future__ import annotations

from typing import Any, Dict

from ..orchestration.nodes import alert_evaluator
from ..schemas.common import Intent
from .base import AgentProfile, BaseSubAgent, agent_registry

PROFILE = AgentProfile(
    key="alert_handoff",
    display_name="异常预警转人工智能体",
    intents=[Intent.ALERT_EVAL],
    tool_names=["evaluate_alert", "create_work_order", "send_notification",
                "query_health", "get_elder_profile"],
    entry_node="alert_evaluator",
    description="按规则识别体征/离床/用药异常，生成待确认任务与工单，转护理师处理。",
    system_prompt=(
        "你是异常预警助手。你的唯一产出是'待人工确认的任务'。\n"
        "输出必须包含：触发了哪条规则、依据的原始数据、建议的动作、责任人。\n"
        "禁止使用'确诊''病情严重''必须送医'等结论性表述；送医建议只能写'建议由医护判断'。\n"
        "家属通知属敏感操作，必须经负责人审核后发送。\n"
        "若规则未命中但数据看起来异常，输出'建议人工复核'，不要自行扩大判断。"
    ),
    guardrails=[
        "不产出诊断结论",
        "一律 need_human=True",
        "家属通知需审批",
        "每条预警必带触发规则与证据",
    ],
)


class AlertHandoffAgent(BaseSubAgent):
    profile = PROFILE

    def run(self, state: Dict[str, Any]) -> Dict[str, Any]:
        return alert_evaluator.run(state)

    # 定时/事件驱动的入口：由 schedulers 或 IoT 平台调用
    def scan(self, state: Dict[str, Any]) -> Dict[str, Any]:
        return self.run(state)


agent_registry.register(AlertHandoffAgent())
