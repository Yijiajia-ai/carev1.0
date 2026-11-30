"""节点公共设施。

所有节点都遵循同一签名：`node(state) -> partial_state`
- 只读 state，只返回自己改动的字段；
- 不做流程跳转（跳转由 graph.decide_next 统一决定）。

这样节点是纯函数，可单测、可重放、可直接搬进 LangGraph。
"""

from __future__ import annotations

from typing import Any, Dict

from ...schemas.common import PermissionScope
from ...tools.base import ToolContext


def ctx_of(state: Dict[str, Any]) -> ToolContext:
    """从状态里构造工具上下文。权限与 trace 一并在内，工具层不再另行取。"""
    return ToolContext(
        trace_id=state.get("trace_id", ""),
        scope=state["scope"],
        elder_id=state.get("elder_id"),
        extra={
            "channel": state.get("channel", "backend"),
            "review_ticket_id": (state.get("review_ticket") or {}).get("ticket_id"),
        },
    )


def mark_done(state: Dict[str, Any], intent: str) -> Dict[str, list]:
    """把某个意图从 pending 移到 done，返回需要合并的字段。"""
    pending = [i for i in state.get("pending_intents", []) if i != intent]
    done = list(state.get("done_intents", []))
    if intent not in done:
        done.append(intent)
    return {"pending_intents": pending, "done_intents": done}


def next_pending(state: Dict[str, Any]) -> str | None:
    pending = state.get("pending_intents") or []
    return pending[0] if pending else None


def scope_of(state: Dict[str, Any]) -> PermissionScope:
    return state["scope"]
