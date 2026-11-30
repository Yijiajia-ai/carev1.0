"""编排层共享状态。

设计要点
--------
1. 用 TypedDict + total=False，节点只返回"自己改动的字段"，
   由 graph.merge() 合并 —— 这正是 LangGraph 的 state 语义，
   换成 LangGraph 时可直接复用本文件，无需改节点签名。
2. 状态里不放 ORM 对象，只放可序列化的 dict，
   便于审计落盘、断点续跑、跨进程传递。
3. pending_intents 是"多智能体联动"的载体：
   一次提问可能同时是活动查询 + 健康查询，用队列串起来，
   避免写死 if-else 组合爆炸。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict

from ..schemas.common import Intent, PermissionScope, SensitiveAction


class AgentState(TypedDict, total=False):
    # ---- 输入（由交互层写入，全程只读） ----
    trace_id: str
    query: str
    channel: str                      # wecom / miniprogram / backend / voice
    scope: PermissionScope
    elder_id: Optional[str]

    # ---- 路由 ----
    intent: Intent                    # 主意图
    pending_intents: List[str]        # 待处理意图队列（值同 Intent）
    done_intents: List[str]           # 已完成意图
    sensitive_action: Optional[SensitiveAction]
    sensitive_text: str

    # ---- 权限 ----
    permission_ok: bool
    permission_reason: str

    # ---- 各节点产出（全部为 dict，见 schemas） ----
    elder_profile: Optional[Dict[str, Any]]
    knowledge_result: Optional[Dict[str, Any]]
    health_result: Optional[Dict[str, Any]]
    alert_result: Optional[Dict[str, Any]]
    activity_result: Optional[Dict[str, Any]]
    action_result: Optional[Dict[str, Any]]

    # ---- 人工 ----
    need_human: bool
    human_review_done: bool
    review_ticket: Optional[Dict[str, Any]]

    # ---- 输出 ----
    answer: Optional[Dict[str, Any]]

    # ---- 控制 ----
    visited: List[str]
    errors: List[str]
    step: int
    suspend_registration: bool        # 预警触发后暂停自动报名


def new_state(trace_id: str, query: str, scope: PermissionScope,
              elder_id: Optional[str] = None,
              channel: str = "backend") -> AgentState:
    """构造初始状态。所有可选字段给默认值，避免节点里到处判 None。"""
    return AgentState(
        trace_id=trace_id,
        query=query,
        channel=channel,
        scope=scope,
        elder_id=elder_id,
        intent=Intent.UNKNOWN,
        pending_intents=[],
        done_intents=[],
        sensitive_action=None,
        sensitive_text="",
        permission_ok=False,
        permission_reason="",
        elder_profile=None,
        knowledge_result=None,
        health_result=None,
        alert_result=None,
        activity_result=None,
        action_result=None,
        need_human=False,
        human_review_done=False,
        review_ticket=None,
        answer=None,
        visited=[],
        errors=[],
        step=0,
        suspend_registration=False,
    )
