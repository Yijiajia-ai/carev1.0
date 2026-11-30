"""节点 8：human_review —— 人工确认节点。

PDF 第 6 步："必要时转人工：涉及医疗判断、护理等级变更、家属重大通知时不自动决策。"

这个节点不产生业务数据，只产生**一张待确认工单**：
写明为什么转、建议谁来处理、以及前置已查到的事实。
护理师在企业微信/机构后台认领后，才算闭环。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from ...schemas.common import HumanReviewTicket, Role, SensitiveAction
from ...security.audit import audit_logger
from ...security.sensitive import human_review_reason
from .base import scope_of

# 谁来接手：护理等级/用药/送医 → 护理师；家属通知 → 管理员审核
ASSIGNEE_BY_ACTION = {
    SensitiveAction.CARE_LEVEL_CHANGE: Role.CAREGIVER,
    SensitiveAction.MEDICATION_ADJUST: Role.CAREGIVER,
    SensitiveAction.HOSPITAL_REFERRAL: Role.CAREGIVER,
    SensitiveAction.FAMILY_NOTIFICATION: Role.ADMIN,
    SensitiveAction.ACTIVITY_FITNESS_JUDGEMENT: Role.CAREGIVER,
}


def _reason(state: Dict[str, Any], action: Optional[SensitiveAction]) -> str:
    """决定工单原因：敏感动作优先，其次预警，再次体征异常，最后兜底。

    面向人的中文说明优先于代码枚举值（工单会被人看到）。
    """
    if action:
        return human_review_reason(action)
    if state.get("sensitive_text"):
        return str(state["sensitive_text"])

    alert = state.get("alert_result") or {}
    if alert.get("triggered"):
        orders = alert.get("work_order_ids") or []
        base = "异常预警待护理师复核"
        return f"{base}（关联工单 {'、'.join(orders)}）" if orders else base

    health = state.get("health_result") or {}
    if health.get("abnormal_flags"):
        return "体征存在异常标记，需护理师复核后处置"

    if state.get("intent_unknown"):
        return "问题表述较宽泛，未能确定具体意图，请护理师确认需求"
    if state.get("errors"):
        return "流程执行异常，转人工协助"

    return human_review_reason(action)


def run(state: Dict[str, Any]) -> Dict[str, Any]:
    action = state.get("sensitive_action")
    if isinstance(action, str):
        try:
            action = SensitiveAction(action)
        except ValueError:
            action = None

    reason = _reason(state, action)

    # 把已经查到的事实打包给人工，避免护理师重复问一遍
    evidence: Dict[str, Any] = {
        "query": state.get("query", ""),
        "elder_id": state.get("elder_id"),
        "health": (state.get("health_result") or {}).get("trend_summary"),
        "alerts": [
            {"type": a["alert_type"], "level": a["level"],
             "rule": a["trigger_rule"], "action": a["suggested_action"]}
            for a in (state.get("alert_result") or {}).get("alerts", [])
        ],
        "activities": [
            {"activity_id": a["activity_id"], "name": a["name"],
             "intensity": a["intensity"], "hint": a["elder_hint"]}
            for a in (state.get("activity_result") or {}).get("activities", [])
        ],
        "acted_by": scope_of(state).actor_id,
    }

    ticket = HumanReviewTicket(
        ticket_id=f"HR{state.get('trace_id', '')[-8:]}",
        reason=reason,
        sensitive_action=action,
        payload=evidence,
        assignee_role=ASSIGNEE_BY_ACTION.get(action, Role.CAREGIVER),
    )

    audit_logger.log(
        trace_id=state.get("trace_id", ""), actor_id=scope_of(state).actor_id,
        role=scope_of(state).role, stage="human_review", action="create_ticket",
        params={"ticket_id": ticket.ticket_id, "reason": reason},
        result_digest=str(ticket.sensitive_action),
        elder_id=state.get("elder_id"), human_intervention=True,
    )

    return {
        "review_ticket": ticket.to_dict(),
        "human_review_done": True,
        "need_human": True,
        "visited": list(state.get("visited", [])) + ["human_review"],
    }
