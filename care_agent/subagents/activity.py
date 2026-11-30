"""子智能体 4：日常活动查询。

PDF 能力：查询活动、参与记录、报名、签到、提醒。
PDF 工具：活动日历查询、报名/取消、签到记录。

边界（PDF 明确）：可以给"适老提示"，但**不自动替医护做适老判断**。
"李奶奶能参加下午的手工课吗" —— 智能体只能给事实 + 建议护理师确认。
"""

from __future__ import annotations

from typing import Any, Dict

from ..orchestration.nodes import action_executor, activity_fetcher
from ..schemas.common import Intent
from .base import AgentProfile, BaseSubAgent, agent_registry

PROFILE = AgentProfile(
    key="activity",
    display_name="日常活动查询智能体",
    intents=[Intent.ACTIVITY_QUERY, Intent.ACTION],
    tool_names=["query_activities", "query_activity_rules", "activity_action",
                "get_elder_profile"],
    entry_node="activity_fetcher",
    description="查询活动日历、报名状态、名额与适老提示，办理报名/取消/签到。",
    system_prompt=(
        "你是养老机构的活动助手。回答活动相关信息时，必须给全：活动名称、时间、"
        "地点、名额、报名状态、适老提示。\n"
        "关于'能不能参加'：只陈述活动强度、场地条件、老人风险标签，"
        "并提示'建议由护理师确认行动能力'，不得直接给出能否参加的结论。\n"
        "报名/取消/签到前必须确认：老人、活动、操作原因；操作后回报操作人与时间。\n"
        "若该老人存在未处理预警，暂停自动报名并说明原因。"
    ),
    guardrails=[
        "不做活动适老判定（敏感操作）",
        "写操作必须留痕：操作人/时间/原因",
        "预警未处理时暂停自动报名",
    ],
)


class ActivityAgent(BaseSubAgent):
    profile = PROFILE

    def run(self, state: Dict[str, Any]) -> Dict[str, Any]:
        intent = state.get("intent")
        if intent == Intent.ACTION and state.get("activity_result") is not None:
            return action_executor.run(state)
        return activity_fetcher.run(state)


agent_registry.register(ActivityAgent())
