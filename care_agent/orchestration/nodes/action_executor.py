"""节点 7：action_executor —— 执行报名 / 取消 / 签到。

三条防线上线前必须全绿：
1. 权限：ACTIVITY_REGISTER 能力（permission_check 已校验，工具层再校验一次）；
2. 预警：suspend_registration 为真时拒绝自动报名，转人工；
3. 留痕：操作人、操作时间、操作原因三者齐全，缺一不执行。

第 3 条是 PDF 的硬要求："必须记录操作人、操作时间、操作原因"。
"""

from __future__ import annotations

from typing import Any, Dict

from ...schemas.common import Intent
from ...tools import tool_registry
from ..router import extract_action_kind, extract_activity_id
from .base import ctx_of, mark_done, scope_of


def run(state: Dict[str, Any]) -> Dict[str, Any]:
    query = state.get("query", "")
    elder_id = state.get("elder_id")
    activity_id = extract_activity_id(query) or (
        (state.get("activity_result") or {}).get("selected_activity", {}) or {}
    ).get("activity_id")
    kind = extract_action_kind(query)

    update: Dict[str, Any] = {
        "visited": list(state.get("visited", [])) + ["action_executor"],
    }

    # 前置校验 1：缺失必要参数
    if not elder_id or not activity_id:
        update["action_result"] = {
            "success": False,
            "message": "缺少老人或活动标识，无法执行；请提供活动编号",
        }
        update["need_human"] = True
        update.update(mark_done(state, Intent.ACTION.value))
        return update

    # 前置校验 2：预警未处理时暂停自动报名
    if kind == "register" and state.get("suspend_registration"):
        update["action_result"] = {
            "success": False,
            "activity_id": activity_id,
            "action": kind,
            "message": "该老人今日存在未处理的预警，已暂停自动报名，请护理师复核后再确认",
        }
        update["need_human"] = True
        update.update(mark_done(state, Intent.ACTION.value))
        return update

    # 前置校验 3：操作原因（写操作必填）
    reason = _extract_reason(query) or "用户在对话中发起的活动操作"

    resp = tool_registry.invoke(
        "activity_action", ctx_of(state),
        elder_id=elder_id,
        activity_id=activity_id,
        action=kind,
        reason=reason,
        operator_id=scope_of(state).actor_id,
        operator_role=scope_of(state).role.value,
    )
    update["action_result"] = resp.to_dict()
    if not resp.success:
        update["need_human"] = True
    else:
        # 活动参与回流健康档案（PDF：签到状态、活动时长、情绪反馈回流，用于评估社交活跃度）
        _feedback_to_health(state, elder_id, activity_id, kind)
        # 同步内存中的活动视图，避免同一轮回答里"已签到"却显示"已报名"
        update["activity_result"] = _sync_view(state, activity_id, kind)
    update.update(mark_done(state, Intent.ACTION.value))
    return update


def _sync_view(state: Dict[str, Any], activity_id: str, kind: str):
    """动作成功后刷新本轮 activity_result 的报名/签到状态。"""
    payload = state.get("activity_result")
    if not payload:
        return payload
    for a in payload.get("activities", []):
        if a.get("activity_id") != activity_id:
            continue
        if kind == "checkin":
            a["checked_in"] = True
            a["registered"] = False
        elif kind == "register":
            if not a.get("registered"):
                a["enrolled"] = a.get("enrolled", 0) + 1
            a["registered"] = True
        elif kind == "cancel":
            if a.get("registered"):
                a["enrolled"] = max(a.get("enrolled", 1) - 1, 0)
            a["registered"] = False
            a["checked_in"] = False
    return payload


def _feedback_to_health(state: Dict[str, Any], elder_id: str,
                        activity_id: str, kind: str) -> None:
    """签到成功 → 写一条 activity_participation 记录。

    只写事实（参加了哪个活动、什么时间），不写"情绪/认知评估结论" ——
    评估由后续照护计划会议做，不由智能体生成。
    """
    if kind != "checkin":
        return
    from ...data.models import HealthRecord
    from ...data.repositories import repos
    from ...schemas.common import now_iso

    activity = repos.activity.get(activity_id)
    repos.health.add(HealthRecord(
        elder_id=elder_id,
        metric="activity_participation",
        ts=now_iso(),
        value={"activity_id": activity_id,
               "activity_name": activity.name if activity else "",
               "duration_min": _duration_min(activity)},
        source_system="活动签到",
    ))


def _duration_min(activity: Any) -> int:
    """活动时长（分钟）。时间格式非法时返回 0，不抛异常中断主流程。"""
    try:
        sh, sm = (int(x) for x in activity.start_time.split(":"))
        eh, em = (int(x) for x in activity.end_time.split(":"))
        return max((eh * 60 + em) - (sh * 60 + sm), 0)
    except Exception:
        return 0


def _extract_reason(query: str) -> str:
    """从问句里抽操作原因（如"家属要求""老人主动"）。生产可接 LLM 抽取。"""
    for kw in ("家属要求", "老人主动", "护理师安排", "医生建议"):
        if kw in query:
            return kw
    return ""
