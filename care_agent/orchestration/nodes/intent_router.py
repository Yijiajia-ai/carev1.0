"""节点 1：intent_router —— 识别意图。

职责：
- 判断这是护理知识 / 健康数据 / 异常预警 / 活动查询 / 写操作；
- 识别多意图（联动场景），生成有序队列；
- 顺带做敏感操作初筛（"能不能参加"这类问法必须走人工）。

不做的事：不查数据、不校验权限。
"""

from __future__ import annotations

from typing import Any, Dict

from ...schemas.common import Intent
from ...security.audit import audit_logger
from ...security.sensitive import requires_human_review
from ..router import intent_router
from .base import scope_of


def run(state: Dict[str, Any]) -> Dict[str, Any]:
    query = state.get("query", "")
    intents, confidence, source = intent_router.route(query)

    need_human, sensitive, reason = requires_human_review(query)

    update: Dict[str, Any] = {
        "intent": intents[0] if intents else Intent.UNKNOWN,
        "pending_intents": [i.value for i in intents],
        "done_intents": [],
        "sensitive_action": sensitive,
        "sensitive_text": reason,
        "need_human": need_human,
        "visited": list(state.get("visited", [])) + ["intent_router"],
    }

    # 完全识别不出意图 → 转人工兜底（PDF：orchestrator 含人工兜底）
    # 注意：这是"没听懂"，不是代码异常，单独标记，避免误报"处理过程中出现异常"
    if intents == [Intent.UNKNOWN]:
        update["need_human"] = True
        update["intent_unknown"] = True

    audit_logger.log(
        trace_id=state.get("trace_id", ""),
        actor_id=scope_of(state).actor_id,
        role=scope_of(state).role,
        stage="intent_router",
        action="route",
        params={"query": query, "intents": update["pending_intents"],
                "confidence": confidence, "via": source,
                "sensitive": sensitive.value if sensitive else None},
        elder_id=state.get("elder_id"),
    )
    return update
