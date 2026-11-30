"""编排引擎：Orchestrator。

两种运行模式，共用同一份节点实现：
1. **内置引擎**（默认）：一个 while 循环 + decide_next 决策函数，
   零依赖、易调试、可打印完整轨迹 —— 适合 MVP 与单测。
2. **LangGraph 引擎**（可选）：build_langgraph() 把同样的节点装进 StateGraph，
   需要 `pip install langgraph`。切换只改一个开关。

PDF 第 2 步到第 7 步的完整链路都在 decide_next 里：
意图识别 → 权限校验 → 路由子智能体 → 生成回答 → 必要时转人工 → 记录审计。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from ..config import settings
from ..schemas.common import Intent, PermissionScope, new_id, now_iso
from ..security.audit import audit_logger
from .nodes import NODES
from .state import AgentState, new_state


# ---------------------------------------------------------------------------
# 意图 → 负责检索/取数的节点
# ---------------------------------------------------------------------------
INTENT_NODE: Dict[str, str] = {
    Intent.KNOWLEDGE_QA.value: "knowledge_retriever",
    Intent.HEALTH_QUERY.value: "health_data_fetcher",
    Intent.ALERT_EVAL.value: "alert_evaluator",
    Intent.ACTIVITY_QUERY.value: "activity_fetcher",
    # 写操作：先取活动上下文，再执行动作（见 decide_next 的动态判断）
    Intent.ACTION.value: "activity_fetcher",
}

# 这些敏感动作必须先转人工、不允许先查数据再答
STOP_BEFORE_FETCH = {"care_level_change", "medication_adjust",
                     "hospital_referral", "family_notification"}


def merge(state: AgentState, update: Dict[str, Any]) -> AgentState:
    """把节点返回的局部更新合并回状态（等价 LangGraph 的默认 reducer）。"""
    merged = dict(state)
    for k, v in update.items():
        merged[k] = v
    return merged  # type: ignore[return-value]


def decide_next(state: AgentState) -> Optional[str]:
    """状态 → 下一个节点。None 表示流程结束。

    这里是整个系统的"控制中枢"，逻辑必须保持可读：
    任何分支都能对应到 PDF 的某一条设计要求。
    """
    visited: List[str] = state.get("visited", [])

    # ① 入口：先识别意图
    if "intent_router" not in visited:
        return "intent_router"

    # ② 再校验权限
    if "permission_check" not in visited:
        return "permission_check"

    # ③ 权限不通过：直接给拒绝话术，不查任何数据
    if not state.get("permission_ok"):
        return None if "response_formatter" in visited else "response_formatter"

    # ④ 高危敏感动作：先转人工，不查数据（避免模型"顺手"给结论）
    action = state.get("sensitive_action")
    action_value = action.value if hasattr(action, "value") else action
    if (state.get("need_human") and not state.get("human_review_done")
            and action_value in STOP_BEFORE_FETCH):
        return "human_review"

    # ⑤ 按意图队列逐个取数（支持多智能体联动）
    #    队列由 intent_router 按"事实 → 业务对象 → 写操作"排好序，
    #    因此这里只取队首，处理完由节点自己 mark_done 出队。
    while state.get("pending_intents"):
        intent_value = state["pending_intents"][0]

        # 写操作：活动上下文已就绪则执行，否则先取活动
        if intent_value == Intent.ACTION.value:
            return ("action_executor" if state.get("activity_result") is not None
                    else "activity_fetcher")

        node = INTENT_NODE.get(intent_value)
        if node:
            return node

        # 未知意图：出队丢弃，避免卡死
        state["pending_intents"] = state["pending_intents"][1:]   # type: ignore[index]

    # ⑥ 事实取完后仍判定需人工 → 生成待确认工单
    if state.get("need_human") and not state.get("human_review_done"):
        return "human_review"

    # ⑦ 模型生成（可选）：有业务数据且未生成过才调用，失败自动回退模板
    if "llm_answer" not in visited and any(
            state.get(key) for key in (
                "knowledge_result", "health_result", "alert_result",
                "activity_result", "action_result",
            )):
        return "llm_answer"

    # ⑧ 收口
    if "response_formatter" not in visited:
        return "response_formatter"
    return None


# ---------------------------------------------------------------------------
# 编排器
# ---------------------------------------------------------------------------
class Orchestrator:
    def __init__(self, max_steps: Optional[int] = None):
        self.max_steps = max_steps or settings.orchestration.max_steps
        self._hooks: List[Callable[[str, AgentState], None]] = []

    def on_step(self, fn: Callable[[str, AgentState], None]) -> None:
        """注册轨迹回调，用于实时观测 / 前端流式展示执行过程。"""
        self._hooks.append(fn)

    def handle(self, query: str, scope: PermissionScope,
               elder_id: Optional[str] = None,
               channel: str = "backend") -> Dict[str, Any]:
        """处理一次请求，返回 {answer, state, trace}。"""
        trace_id = new_id("T")
        state = new_state(trace_id, query, scope, elder_id, channel)
        trace: List[Dict[str, Any]] = []

        for _ in range(self.max_steps):
            node = decide_next(state)
            if node is None:
                break

            try:
                update = NODES[node](state)
            except Exception as exc:                      # 节点级故障隔离
                state = merge(state, {
                    "errors": list(state.get("errors", [])) + [f"{node}: {exc}"],
                    "visited": list(state.get("visited", [])) + [node],
                    "need_human": True,
                    "pending_intents": [],
                })
                trace.append({"node": node, "error": str(exc)})
                # 任一节点失败都收敛到人工，不让异常穿透到用户
                if node != "human_review" and not state.get("human_review_done"):
                    node = "human_review"
                    state = merge(state, NODES[node](state))
                break

            state = merge(state, update)
            state["step"] = state.get("step", 0) + 1
            trace.append({"node": node, "visited": len(state.get("visited", []))})
            for hook in self._hooks:
                hook(node, state)

            if node == "response_formatter":
                break

        if state.get("answer") is None:
            # 兜底：任何情况下都要有回复，并把失败节点写进轨迹便于排查
            state = merge(state, NODES["response_formatter"](state))
            trace.append({"node": "response_formatter", "fallback": True})

        audit_logger.log(
            trace_id=trace_id, actor_id=scope.actor_id, role=scope.role,
            stage="orchestrator", action="complete",
            params={"trace": [t["node"] for t in trace],
                    "errors": state.get("errors", [])},
            elder_id=elder_id, human_intervention=bool(state.get("need_human")),
        )

        return {
            "answer": state.get("answer"),
            "state": state,
            "trace": trace,
            "trace_id": trace_id,
            "handled_at": now_iso(),
        }


# ---------------------------------------------------------------------------
# 可选：LangGraph 装配
# ---------------------------------------------------------------------------
def build_langgraph():
    """把同一批节点装进 LangGraph StateGraph。

    未安装 langgraph 时抛 ImportError，不影响内置引擎。
    条件边复用 decide_next，保证两种引擎行为一致。
    """
    try:
        from langgraph.graph import END, StateGraph
    except ImportError as exc:      # pragma: no cover
        raise ImportError(
            "未安装 langgraph，执行 `pip install langgraph` 后重试"
        ) from exc

    graph = StateGraph(AgentState)
    for name, fn in NODES.items():
        graph.add_node(name, fn)

    graph.set_entry_point("intent_router")
    graph.add_conditional_edges(
        "intent_router",
        decide_next,
        {name: name for name in NODES} | {END: END},
    )
    for name in NODES:
        if name in ("intent_router", "response_formatter"):
            continue
        graph.add_conditional_edges(
            name, decide_next, {n: n for n in NODES} | {END: END}
        )
    graph.add_edge("response_formatter", END)
    return graph.compile()


orchestrator = Orchestrator()
