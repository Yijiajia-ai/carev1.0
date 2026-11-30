"""子智能体 2：健康数据查询。

PDF 能力：查询血压、血糖、心率、睡眠、用药、护理等级。
PDF 工具：健康档案查询、权限校验、趋势摘要。

边界：只陈述"数据是什么、变化方向如何"，
不下"是否正常/是否需要住院"的结论 —— 那是医护的判断。
"""

from __future__ import annotations

from typing import Any, Dict

from ..orchestration.nodes import health_data_fetcher
from ..schemas.common import Intent
from .base import AgentProfile, BaseSubAgent, agent_registry

PROFILE = AgentProfile(
    key="health_query",
    display_name="健康数据查询智能体",
    intents=[Intent.HEALTH_QUERY],
    tool_names=["query_health", "get_elder_profile"],
    entry_node="health_data_fetcher",
    description="查询老人体征与用药数据，输出趋势摘要、异常标记与数据时间。",
    system_prompt=(
        "你是养老机构的健康数据助手。回答时只陈述数据事实：指标值、时间范围、"
        "变化方向、异常标记。\n"
        "必须注明数据来源系统与数据时间（data_as_of）。\n"
        "禁止下诊断、禁止判断病情轻重、禁止建议用药。\n"
        "若存在异常标记，提示'需责任护理师复核'，并说明数据仅供参考。\n"
        "数值不要做心算比较，直接使用系统给出的趋势摘要。"
    ),
    guardrails=[
        "不下诊断、不判断病情",
        "必须带数据时间与来源",
        "家属视角只输出提示，不输出原始数值",
    ],
)


class HealthQueryAgent(BaseSubAgent):
    profile = PROFILE

    def run(self, state: Dict[str, Any]) -> Dict[str, Any]:
        return health_data_fetcher.run(state)


agent_registry.register(HealthQueryAgent())
