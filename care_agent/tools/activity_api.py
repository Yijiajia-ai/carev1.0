"""工具 5 / 6：活动查询 + 活动报名/取消/签到。

两条硬规则（PDF 明确）：
1. 查询返回必须包含 活动名称/时间/地点/名额/报名状态/适老提示；
2. 写操作必须记录 操作人、操作时间、操作原因。

关于"适老提示"：这里只做**信息提示**（强度、场地、注意事项），
绝不产出"能/不能参加"的结论 —— 那是敏感操作，走 human_review。
"""

from __future__ import annotations

from typing import List, Optional

from ..data import repos
from ..schemas.activity import (
    ActivityActionRequest,
    ActivityActionResponse,
    ActivityItem,
    ActivityQuery,
    ActivityResponse,
)
from ..schemas.common import Capability, now_iso
from .base import ToolContext, ToolSpec, tool_registry

VALID_ACTIONS = {"register", "cancel", "checkin"}


def _elder_hint(intensity: str, risk_tags: List[str]) -> str:
    """拼装适老提示：陈述事实 + 建议由护理师确认，不给结论。"""
    base = {
        "low": "低强度坐姿活动，可轮椅参加",
        "medium": "含站立或行走，建议护理师先评估行动能力",
        "high": "强度较高，需医护评估后参加",
    }.get(intensity, "")
    warns: List[str] = []
    if "跌倒风险" in risk_tags and intensity in ("medium", "high"):
        warns.append("有跌倒风险标签，建议全程陪同")
    if "高血压" in risk_tags and intensity in ("medium", "high"):
        warns.append("血压异常当日不建议参加")
    if "糖尿病" in risk_tags:
        warns.append("注意活动前后血糖与补餐")
    return "；".join([b for b in [base, *warns] if b])


def query_activities(ctx: ToolContext, date: str = "", building: str = "",
                     activity_type: str = "",
                     elder_id: Optional[str] = None,
                     **_: object) -> ActivityResponse:
    q = ActivityQuery(date=date, building=building,
                      activity_type=activity_type, elder_id=elder_id)
    rows = repos.activity.search(q.date, q.building, q.activity_type)
    if not rows:
        return ActivityResponse(message="所选条件下暂无活动")

    risk_tags: List[str] = []
    if q.elder_id:
        elder = repos.elder.get(q.elder_id)
        risk_tags = list(elder.get("risk_tags", [])) if elder else []

    items: List[ActivityItem] = []
    for a in rows:
        enroll = (repos.activity.enrollment_of(a.activity_id, q.elder_id)
                  if q.elder_id else None)
        stats = repos.activity.stats(a.activity_id)
        items.append(ActivityItem(
            activity_id=a.activity_id,
            name=a.name,
            start_time=a.start_time,
            end_time=a.end_time,
            location=a.location,
            capacity=a.capacity,
            enrolled=stats["registered"] + stats["checked_in"],
            registered=bool(enroll and enroll.status == "registered"),
            checked_in=bool(enroll and enroll.status == "checked_in"),
            elder_hint=_elder_hint(a.intensity, risk_tags) or a.elder_hint,
            intensity=a.intensity,
        ))
    return ActivityResponse(activities=items, message="ok")


def query_activity_rules(ctx: ToolContext, activity_id: str, **_: object) -> dict:
    """活动规则查询：供"知识问答 + 活动查询"联动时说明参与条件。"""
    a = repos.activity.get(activity_id)
    if not a:
        return {"found": False}
    return {
        "found": True,
        "activity_id": a.activity_id,
        "name": a.name,
        "intensity": a.intensity,
        "rules": list(a.rules),
        "elder_hint": a.elder_hint,
    }


def _do_action(ctx: ToolContext, req: ActivityActionRequest) -> ActivityActionResponse:
    # 写操作三要素校验：操作人、动作、原因
    if not req.operator_id:
        return ActivityActionResponse(False, req.activity_id, req.action,
                                      message="写操作必须提供操作人 operator_id")
    if req.action not in VALID_ACTIONS:
        return ActivityActionResponse(False, req.activity_id, req.action,
                                      message=f"非法动作 {req.action}")
    if not req.reason:
        return ActivityActionResponse(False, req.activity_id, req.action,
                                      message="写操作必须填写操作原因（审计要求）")

    activity = repos.activity.get(req.activity_id)
    if not activity:
        return ActivityActionResponse(False, req.activity_id, req.action,
                                      message="活动不存在")

    if req.action == "register":
        stats = repos.activity.stats(req.activity_id)
        if stats["registered"] + stats["checked_in"] >= activity.capacity:
            return ActivityActionResponse(False, req.activity_id, req.action,
                                          message="名额已满，可排队候补")
        rec = repos.activity.enroll(req.activity_id, req.elder_id,
                                    req.operator_id, req.operator_role, req.reason)
    elif req.action == "cancel":
        rec = repos.activity.cancel(req.activity_id, req.elder_id,
                                    req.operator_id, req.operator_role, req.reason)
    else:
        rec = repos.activity.checkin(req.activity_id, req.elder_id,
                                     req.operator_id, req.operator_role)

    return ActivityActionResponse(
        success=True,
        activity_id=req.activity_id,
        action=req.action,
        operator_id=req.operator_id,
        operated_at=rec.operated_at or now_iso(),
        reason=req.reason,
        message="操作成功",
    )


def activity_action(ctx: ToolContext, elder_id: str, activity_id: str,
                    action: str, reason: str = "",
                    operator_id: Optional[str] = None,
                    operator_role: Optional[str] = None,
                    **_: object) -> ActivityActionResponse:
    req = ActivityActionRequest(
        elder_id=elder_id,
        activity_id=activity_id,
        action=action,
        operator_role=operator_role or ctx.scope.role.value,
        operator_id=operator_id or ctx.scope.actor_id,
        reason=reason,
    )
    return _do_action(ctx, req)


def register() -> None:
    tool_registry.register(ToolSpec(
        name="query_activities",
        description="按日期/楼栋/类型查询活动日历，返回活动名称、时间、地点、名额、"
                    "报名状态与适老提示（仅提示，不做参加判定）。",
        handler=query_activities,
        capability=Capability.ACTIVITY_READ,
    ))
    tool_registry.register(ToolSpec(
        name="query_activity_rules",
        description="查询单个活动的参与规则与强度分级。",
        handler=query_activity_rules,
        capability=Capability.ACTIVITY_READ,
    ))
    tool_registry.register(ToolSpec(
        name="activity_action",
        description="活动报名/取消/签到。必须提供操作人、动作与操作原因，写操作全部审计留痕。",
        handler=activity_action,
        capability=Capability.ACTIVITY_REGISTER,
        write=True,
    ))
