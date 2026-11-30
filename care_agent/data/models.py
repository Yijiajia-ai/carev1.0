"""业务数据层的领域模型（内部表结构）。

与 schemas 的区别：
- schemas 是「对外接口契约」，跨智能体共享，字段稳定、面向调用方；
- models 是「对内存储结构」，可以带状态字段、内部 ID、更新时间，面向持久化。
两者分离后，底层换库（SQLite → MySQL → 养老SaaS）不影响上层契约。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class HealthRecord:
    """一条体征记录，对应业务库 health_record 表。"""

    elder_id: str
    metric: str                  # blood_pressure / heart_rate / sleep / medication
    ts: str                      # 2026-10-27T08:00:00+08:00
    value: Any                   # 160/95 或 {"systolic":160,"diastolic":95}
    unit: str = ""
    flag: str = "normal"         # normal / high / low / missing
    source_system: str = "养老SaaS"


@dataclass
class CareRecord:
    """护理记录：护理师交接班记录、处置记录。"""

    record_id: str
    elder_id: str
    caregiver_id: str
    content: str
    recorded_at: str
    record_type: str = "routine"   # routine / handover / incident


@dataclass
class ActivityRecord:
    """活动日历中的一个活动。"""

    activity_id: str
    name: str
    date: str
    start_time: str
    end_time: str
    location: str
    building: str
    capacity: int
    activity_type: str = "手工课"
    intensity: str = "low"                # low / medium / high
    # 活动规则：由运营维护，供知识库与适老提示使用
    rules: List[str] = field(default_factory=list)
    elder_hint: str = ""


@dataclass
class EnrollmentRecord:
    """报名签到记录。写操作必须留痕：谁、何时、为什么。"""

    activity_id: str
    elder_id: str
    status: str = "registered"   # registered / cancelled / checked_in
    operator_id: str = ""
    operator_role: str = ""
    reason: str = ""
    operated_at: str = ""


@dataclass
class WorkOrderRecord:
    """工单：由异常预警产生，或人工创建。"""

    order_id: str
    elder_id: str
    title: str
    source: str = "alert"        # alert / manual
    related_alert: Optional[str] = None
    assignee_id: Optional[str] = None
    status: str = "open"         # open / processing / closed
    created_at: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AlertEventRecord:
    """预警事件：保留触发规则与证据，便于回溯"为什么报"。"""

    event_id: str
    elder_id: str
    alert_type: str
    level: str
    trigger_rule: str
    evidence: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    acknowledged: bool = False


@dataclass
class StaffRecord:
    """员工：护理师/运营/管理员，用于区域授权与工单指派。"""

    staff_id: str
    name: str
    role: str
    area: List[str] = field(default_factory=list)
