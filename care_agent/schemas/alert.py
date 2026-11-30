"""接口 4：异常预警接口。

PDF 核心约束：预警不直接下诊断，只生成待确认任务。
因此返回体里没有 diagnosis 字段，只有 suggested_action 与 review 工单。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


class AlertLevel:
    """预警等级常量（方案示例中出现 medium / high）。"""

    INFO = "info"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass
class AlertEvalRequest:
    elder_id: str
    # 可选：直接给定唤醒评估的体征窗口；为空则由 alert_evaluator 拉取近 24h 数据
    window_hours: int = 24
    trigger_source: str = "scheduler"   # scheduler / iot / manual / orchestrator


@dataclass
class AlertResult:
    alert_type: str                 # blood_pressure_high / night_wandering / medication_skip
    level: str                      # info / medium / high
    trigger_rule: str               # 连续3次收缩压>160
    suggested_action: str           # 通知责任护理师复核
    need_human: bool = True         # 预警一律需人工确认
    evidence: Dict[str, Any] = field(default_factory=dict)
    data_as_of: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AlertEvalResponse:
    elder_id: str
    triggered: bool
    alerts: List[AlertResult] = field(default_factory=list)
    # 是否自动暂停该老人的活动报名（PDF「异常预警 + 活动查询」联动要求）
    suspend_activity_registration: bool = False
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "elder_id": self.elder_id,
            "triggered": self.triggered,
            "alerts": [a.to_dict() for a in self.alerts],
            "suspend_activity_registration": self.suspend_activity_registration,
            "message": self.message,
        }
