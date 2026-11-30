"""节点 3：knowledge_retriever —— 检索护理知识。

对应子智能体「护理知识问答」。
输出四要素：答案片段 / 来源文档 / 适用场景 / 是否需要人工确认。
"""

from __future__ import annotations

from typing import Any, Dict

from ...schemas.common import Intent
from ...tools import tool_registry
from .base import ctx_of, mark_done


def run(state: Dict[str, Any]) -> Dict[str, Any]:
    query = state.get("query", "")
    resp = tool_registry.invoke(
        "search_knowledge", ctx_of(state),
        query=query,
        elder_id=state.get("elder_id"),
    )

    update: Dict[str, Any] = {
        "knowledge_result": resp.to_dict(),
        "visited": list(state.get("visited", [])) + ["knowledge_retriever"],
    }
    # 注意：知识片段标注 need_human 只表示"执行前建议人工确认"，
    # 属于回答里的提示语，**不应**据此建工单 —— 否则每个 SOP 提问都会占满人工队列。
    # 真正需要建工单的是敏感动作（在 intent_router 里识别）。
    update.update(mark_done(state, Intent.KNOWLEDGE_QA.value))
    return update
