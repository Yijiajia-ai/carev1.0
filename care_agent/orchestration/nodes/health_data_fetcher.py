"""节点 4：health_data_fetcher —— 查询健康数据。

对应子智能体「健康数据查询」。
三件事：
1. 拉时间序列（工具已算好趋势，避免让模型算数）；
2. 按角色做隐私隔离（家属只看提示，不看原始数值）；
3. 记录数据来源与时间戳，供回答溯源。
"""

from __future__ import annotations

from typing import Any, Dict

from ...schemas.common import Capability, Intent
from ...security.privacy import filter_health_for_role
from ...tools import tool_registry
from ...tools.health_api import trend_summary
from .base import ctx_of, mark_done, scope_of


def run(state: Dict[str, Any]) -> Dict[str, Any]:
    elder_id = state.get("elder_id")
    if not elder_id:
        update: Dict[str, Any] = {
            "errors": list(state.get("errors", [])) + ["缺少 elder_id，无法查询健康数据"],
            "health_result": {"message": "请指定要查询的老人"},
            "visited": list(state.get("visited", [])) + ["health_data_fetcher"],
        }
        update.update(mark_done(state, Intent.HEALTH_QUERY.value))
        return update

    resp = tool_registry.invoke("query_health", ctx_of(state), elder_id=elder_id)
    payload = filter_health_for_role(resp, scope_of(state))
    payload["trend_summary"] = trend_summary(resp)

    update = {
        "health_result": payload,
        "visited": list(state.get("visited", [])) + ["health_data_fetcher"],
    }
    # 先出队 HEALTH_QUERY，再插入预警意图 —— 顺序反了会被 mark_done 覆盖
    update.update(mark_done(state, Intent.HEALTH_QUERY.value))

    # 出现异常标记时，联动机器规则引擎做一次正式评估（PDF「健康数据 → 异常预警 → 执行层」）。
    # 只有具备 ALERT_READ 的角色才联动：家属端看不到异常标记，也不该被拖进人工队列。
    if resp.abnormal_flags:
        can_alert = scope_of(state).has(Capability.ALERT_READ)
        if can_alert:
            update["need_human"] = True
        already = (Intent.ALERT_EVAL.value in state.get("pending_intents", [])
                   or Intent.ALERT_EVAL.value in state.get("done_intents", []))
        if can_alert and not already:
            # 预警优先于活动查询处理，保证"能不能参加"类问题在报名前已知风险
            update["pending_intents"] = (
                [Intent.ALERT_EVAL.value] + list(update["pending_intents"])
            )
    return update
