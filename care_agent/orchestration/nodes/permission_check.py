"""节点 2：permission_check —— 校验权限。

PDF 第 3 步："确认用户角色和可访问的老人/区域"。

两层校验：
1. 数据边界：这个角色能不能看这位老人（家属绑定 / 护理师负责区域）；
2. 能力边界：这个角色能不能做这类事（查健康 / 报名 / 处理预警）。

校验失败直接终止流程，由 response_formatter 输出拒绝话术。
注意：权限失败**不转人工** —— 这是越权，不是"需人判断"，转人工会把队列打满。
"""

from __future__ import annotations

from typing import Any, Dict

from ...schemas.common import Capability, Intent
from ...security.audit import audit_logger
from ...security.rbac import check_capability, check_elder_access
from ...tools import tool_registry
from .base import ctx_of, scope_of

# 意图 → 所需能力（元组表示"满足任一即可"）。
# 健康查询允许 HEALTH_HINT_READ：家属可拿非敏感提示，但看不到原始数值，
# 真正的字段级裁剪在 privacy.filter_health_for_role 里做。
INTENT_CAPABILITY = {
    Intent.KNOWLEDGE_QA: (Capability.KNOWLEDGE_READ,),
    Intent.HEALTH_QUERY: (Capability.HEALTH_READ, Capability.HEALTH_HINT_READ),
    Intent.ALERT_EVAL: (Capability.ALERT_READ,),
    Intent.ACTIVITY_QUERY: (Capability.ACTIVITY_READ,),
    Intent.ACTION: (Capability.ACTIVITY_REGISTER,),
}


def run(state: Dict[str, Any]) -> Dict[str, Any]:
    scope = scope_of(state)
    elder_id = state.get("elder_id")

    # 1) 老人维度：先取档案拿区域，再做区域/绑定校验
    profile = None
    if elder_id:
        try:
            resp = tool_registry.invoke("get_elder_profile", ctx_of(state),
                                        elder_id=elder_id)
            profile = resp.profile.to_dict() if resp.found and resp.profile else None
        except Exception:
            profile = None

        area = (profile or {}).get("building")
        ok, reason = check_elder_access(scope, elder_id, area)
        if not ok:
            return {
                "permission_ok": False,
                "permission_reason": reason,
                "elder_profile": profile,
                "visited": list(state.get("visited", [])) + ["permission_check"],
            }

    # 2) 能力维度：只要有一个意图不满足就整体拒绝（避免半截回答）
    for intent_value in state.get("pending_intents", []):
        try:
            intent = Intent(intent_value)
        except ValueError:
            continue
        caps = INTENT_CAPABILITY.get(intent)
        if not caps:
            continue
        results = [check_capability(scope, c) for c in caps]
        if not any(ok for ok, _ in results):
            reason = results[0][1]
            audit_logger.log(
                trace_id=state.get("trace_id", ""), actor_id=scope.actor_id,
                role=scope.role, stage="permission_check", action="denied",
                params={"intent": intent_value,
                        "capabilities": [c.value for c in caps]},
                result_digest=reason, elder_id=elder_id,
            )
            return {
                "permission_ok": False,
                "permission_reason": reason,
                "elder_profile": profile,
                "visited": list(state.get("visited", [])) + ["permission_check"],
            }

    audit_logger.log(
        trace_id=state.get("trace_id", ""), actor_id=scope.actor_id,
        role=scope.role, stage="permission_check", action="pass",
        params={"intents": state.get("pending_intents", [])},
        elder_id=elder_id,
    )
    return {
        "permission_ok": True,
        "permission_reason": "",
        "elder_profile": profile,
        "visited": list(state.get("visited", [])) + ["permission_check"],
    }
