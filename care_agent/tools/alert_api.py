"""工具 4：异常预警评估 + 工单创建。

关键设计：这个工具**只产出"待确认任务"**，不产出诊断，不直接推送家属。
PDF 原话："预警不直接下诊断，只生成待确认任务。"
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..config import settings
from ..data import repos
from ..schemas.alert import AlertEvalRequest, AlertEvalResponse, AlertResult
from ..schemas.common import Capability
from .base import ToolContext, ToolSpec, tool_registry
from .rule_engine import RuleEngine, suspend_registration

_engine = RuleEngine()


def evaluate_alert(ctx: ToolContext, elder_id: str,
                   window_hours: Optional[int] = None,
                   trigger_source: str = "orchestrator",
                   **_: object) -> AlertEvalResponse:
    req = AlertEvalRequest(
        elder_id=elder_id,
        window_hours=window_hours or settings.alert.window_hours,
        trigger_source=trigger_source,
    )
    records = repos.health.query(req.elder_id, [], "", "")   # 全量指标
    alerts: List[AlertResult] = _engine.evaluate(records)

    # 预警事件落库，便于后续"为什么报"的回溯
    for a in alerts:
        repos.alert_event.record(elder_id, a.alert_type, a.level,
                                 a.trigger_rule, a.evidence)

    return AlertEvalResponse(
        elder_id=elder_id,
        triggered=bool(alerts),
        alerts=alerts,
        suspend_activity_registration=suspend_registration(alerts),
        message="已生成待确认任务" if alerts else "窗口内无异常",
    )


def create_work_order(ctx: ToolContext, elder_id: str, title: str,
                      payload: Optional[Dict[str, Any]] = None,
                      related_alert: Optional[str] = None,
                      **_: object):
    """预警 → 工单。工单是推给执行层的载体，不是诊断结论。"""
    return repos.work_order.create(
        elder_id=elder_id,
        title=title,
        payload=payload or {},
        related_alert=related_alert,
    )


def register() -> None:
    tool_registry.register(ToolSpec(
        name="evaluate_alert",
        description="基于近 N 小时体征数据运行预警规则（血压/心率/夜间离床/漏服药），"
                    "产出待确认任务，不下诊断。",
        handler=evaluate_alert,
        capability=Capability.ALERT_READ,
    ))
    tool_registry.register(ToolSpec(
        name="create_work_order",
        description="为预警创建处理工单，指派给责任护理师。",
        handler=create_work_order,
        capability=Capability.ALERT_HANDLE,
        write=True,
    ))
