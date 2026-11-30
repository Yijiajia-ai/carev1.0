"""智能体编排层：意图识别 → 权限校验 → 路由子智能体 → 工具调用 → 人工兜底。

对外只有一个入口：Orchestrator.handle()。
所有交互端（企业微信/小程序/后台）都只调这个方法。
"""

from .graph import Orchestrator, build_langgraph, decide_next, orchestrator
from .router import IntentRouter, intent_router
from .state import AgentState, new_state

__all__ = [
    "Orchestrator", "orchestrator", "build_langgraph", "decide_next",
    "IntentRouter", "intent_router", "AgentState", "new_state",
]
