"""编排层九个节点。

每个节点都是 `run(state) -> partial_state` 的纯函数，
名字与 PDF「可以用 LangGraph 实现状态机，每个节点负责」清单一一对应。
"""

from . import (
    action_executor,
    activity_fetcher,
    alert_evaluator,
    health_data_fetcher,
    human_review,
    intent_router,
    knowledge_retriever,
    llm_answer,
    permission_check,
    response_formatter,
)

# 节点注册表：graph.decide_next 用节点名查函数
NODES = {
    "intent_router": intent_router.run,
    "permission_check": permission_check.run,
    "knowledge_retriever": knowledge_retriever.run,
    "health_data_fetcher": health_data_fetcher.run,
    "alert_evaluator": alert_evaluator.run,
    "activity_fetcher": activity_fetcher.run,
    "action_executor": action_executor.run,
    "human_review": human_review.run,
    "llm_answer": llm_answer.run,
    "response_formatter": response_formatter.run,
}

__all__ = ["NODES"] + list(NODES)
