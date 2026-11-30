"""节点 5：alert_evaluator —— 评估异常。

对应子智能体「异常预警转人工」。
强约束（PDF 原话）：预警不直接下诊断，只生成待确认任务。

所以这个节点做的事是：
1. 跑规则引擎；
2. 命中就把预警落库 + 建工单，指派给责任护理师；
3. 标记 need_human=True，并把 suspend_registration 传给活动节点。
"""

from __future__ import annotations

from typing import Any, Dict

from ...schemas.common import Intent
from ...tools import tool_registry
from .base import ctx_of, mark_done


def run(state: Dict[str, Any]) -> Dict[str, Any]:
    elder_id = state.get("elder_id")
    if not elder_id:
        update: Dict[str, Any] = {
            "alert_result": {"triggered": False, "message": "请指定要评估的老人"},
            "visited": list(state.get("visited", [])) + ["alert_evaluator"],
        }
        update.update(mark_done(state, Intent.ALERT_EVAL.value))
        return update

    resp = tool_registry.invoke("evaluate_alert", ctx_of(state), elder_id=elder_id)
    update: Dict[str, Any] = {
        "alert_result": resp.to_dict(),
        "suspend_registration": resp.suspend_activity_registration,
        "visited": list(state.get("visited", [])) + ["alert_evaluator"],
    }

    if resp.triggered:
        update["need_human"] = True
        # 每条预警建一张工单，推到执行层
        order_ids = []
        for alert in resp.alerts:
            order = tool_registry.invoke(
                "create_work_order", ctx_of(state),
                elder_id=elder_id,
                title=f"{alert.alert_type}：{alert.trigger_rule}",
                payload={"suggested_action": alert.suggested_action,
                         "level": alert.level,
                         "evidence": alert.evidence},
            )
            order_ids.append(order.order_id)
        update["alert_result"]["work_order_ids"] = order_ids

    update.update(mark_done(state, Intent.ALERT_EVAL.value))
    return update
