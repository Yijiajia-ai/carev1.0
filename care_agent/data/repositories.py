"""仓储层：抽象接口 + Mock 实现 + 全局单例 repos。

上层只依赖这里的方法契约，后续换成真实 HIS / 养老 SaaS 时，
新增一个实现并在 Repositories 中替换即可，编排层与工具层零改动。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from ..schemas.common import new_id, now_iso
from . import mock_db
from .models import (
    ActivityRecord,
    AlertEventRecord,
    CareRecord,
    EnrollmentRecord,
    HealthRecord,
    StaffRecord,
    WorkOrderRecord,
)


# ---------------------------------------------------------------------------
# 抽象接口
# ---------------------------------------------------------------------------
class ElderRepository(ABC):
    @abstractmethod
    def get(self, elder_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def list(self) -> List[Dict[str, Any]]: ...


class HealthRepository(ABC):
    @abstractmethod
    def query(self, elder_id: str, metrics: List[str],
              start_date: str, end_date: str) -> List[HealthRecord]: ...

    @abstractmethod
    def add(self, record: HealthRecord) -> None: ...


class ActivityRepository(ABC):
    @abstractmethod
    def search(self, date: str, building: str, activity_type: str) -> List[ActivityRecord]: ...

    @abstractmethod
    def get(self, activity_id: str) -> Optional[ActivityRecord]: ...

    @abstractmethod
    def enrollment_of(self, activity_id: str, elder_id: str) -> Optional[EnrollmentRecord]: ...

    @abstractmethod
    def stats(self, activity_id: str) -> Dict[str, int]: ...

    @abstractmethod
    def enroll(self, activity_id: str, elder_id: str, operator_id: str,
               operator_role: str, reason: str) -> EnrollmentRecord: ...

    @abstractmethod
    def cancel(self, activity_id: str, elder_id: str, operator_id: str,
               operator_role: str, reason: str) -> EnrollmentRecord: ...

    @abstractmethod
    def checkin(self, activity_id: str, elder_id: str, operator_id: str,
                operator_role: str = "", reason: str = "") -> EnrollmentRecord: ...


class AlertEventRepository(ABC):
    @abstractmethod
    def record(self, elder_id: str, alert_type: str, level: str,
               trigger_rule: str, evidence: Dict[str, Any]) -> AlertEventRecord: ...


class WorkOrderRepository(ABC):
    @abstractmethod
    def create(self, *, elder_id: str, title: str, payload: Dict[str, Any],
               related_alert: Optional[str] = None) -> WorkOrderRecord: ...


class CareRepository(ABC):
    @abstractmethod
    def list_by_elder(self, elder_id: str) -> List[CareRecord]: ...


class StaffRepository(ABC):
    @abstractmethod
    def get(self, staff_id: str) -> Optional[StaffRecord]: ...

    @abstractmethod
    def list(self) -> List[StaffRecord]: ...


# ---------------------------------------------------------------------------
# Mock 实现（直接读写 mock_db 中的内存列表）
# ---------------------------------------------------------------------------
class MockElderRepository(ElderRepository):
    def get(self, elder_id: str) -> Optional[Dict[str, Any]]:
        return next((e for e in mock_db.ELDERS if e["elder_id"] == elder_id), None)

    def list(self) -> List[Dict[str, Any]]:
        return list(mock_db.ELDERS)


class MockHealthRepository(HealthRepository):
    def query(self, elder_id: str, metrics: List[str],
              start_date: str, end_date: str) -> List[HealthRecord]:
        rows = [r for r in mock_db.HEALTH_RECORDS if r.elder_id == elder_id]
        if metrics:
            rows = [r for r in rows if r.metric in metrics]
        start = start_date + "T00:00:00" if start_date and len(start_date) == 10 else start_date
        end = end_date + "T23:59:59" if end_date and len(end_date) == 10 else end_date
        if start:
            rows = [r for r in rows if r.ts >= start]
        if end:
            rows = [r for r in rows if r.ts <= end]
        return list(rows)

    def add(self, record: HealthRecord) -> None:
        mock_db.HEALTH_RECORDS.append(record)


class MockActivityRepository(ActivityRepository):
    def search(self, date: str, building: str, activity_type: str) -> List[ActivityRecord]:
        rows = list(mock_db.ACTIVITIES)
        if date:
            rows = [r for r in rows if r.date == date]
        if building:
            rows = [r for r in rows if r.building == building]
        if activity_type:
            rows = [r for r in rows if r.activity_type == activity_type]
        return rows

    def get(self, activity_id: str) -> Optional[ActivityRecord]:
        return next((a for a in mock_db.ACTIVITIES if a.activity_id == activity_id), None)

    def enrollment_of(self, activity_id: str, elder_id: str) -> Optional[EnrollmentRecord]:
        return next(
            (e for e in mock_db.ENROLLMENTS
             if e.activity_id == activity_id and e.elder_id == elder_id),
            None,
        )

    def stats(self, activity_id: str) -> Dict[str, int]:
        rows = [e for e in mock_db.ENROLLMENTS if e.activity_id == activity_id]
        return {
            "registered": sum(1 for e in rows if e.status == "registered"),
            "checked_in": sum(1 for e in rows if e.status == "checked_in"),
        }

    def _upsert(self, activity_id: str, elder_id: str, operator_id: str,
                operator_role: str, reason: str, status: str) -> EnrollmentRecord:
        rec = self.enrollment_of(activity_id, elder_id)
        if rec is None:
            rec = EnrollmentRecord(activity_id, elder_id)
            mock_db.ENROLLMENTS.append(rec)
        rec.status = status
        rec.operator_id = operator_id
        rec.operator_role = operator_role
        rec.reason = reason
        rec.operated_at = now_iso()
        return rec

    def enroll(self, activity_id: str, elder_id: str, operator_id: str,
               operator_role: str, reason: str) -> EnrollmentRecord:
        return self._upsert(activity_id, elder_id, operator_id, operator_role, reason, "registered")

    def cancel(self, activity_id: str, elder_id: str, operator_id: str,
               operator_role: str, reason: str) -> EnrollmentRecord:
        return self._upsert(activity_id, elder_id, operator_id, operator_role, reason, "cancelled")

    def checkin(self, activity_id: str, elder_id: str, operator_id: str,
                operator_role: str = "", reason: str = "") -> EnrollmentRecord:
        return self._upsert(activity_id, elder_id, operator_id, operator_role, reason, "checked_in")


class MockAlertEventRepository(AlertEventRepository):
    def record(self, elder_id: str, alert_type: str, level: str,
               trigger_rule: str, evidence: Dict[str, Any]) -> AlertEventRecord:
        rec = AlertEventRecord(
            event_id=new_id("AE"), elder_id=elder_id, alert_type=alert_type,
            level=level, trigger_rule=trigger_rule,
            evidence=dict(evidence or {}), created_at=now_iso(),
        )
        mock_db.ALERT_EVENTS.append(rec)
        return rec


class MockWorkOrderRepository(WorkOrderRepository):
    def create(self, *, elder_id: str, title: str, payload: Dict[str, Any],
               related_alert: Optional[str] = None) -> WorkOrderRecord:
        rec = WorkOrderRecord(
            order_id=new_id("WO"), elder_id=elder_id, title=title,
            source="alert", related_alert=related_alert,
            status="open", created_at=now_iso(), payload=dict(payload or {}),
        )
        mock_db.WORK_ORDERS.append(rec)
        return rec


class MockCareRepository(CareRepository):
    def list_by_elder(self, elder_id: str) -> List[CareRecord]:
        return [r for r in mock_db.CARE_RECORDS if r.elder_id == elder_id]


class MockStaffRepository(StaffRepository):
    def get(self, staff_id: str) -> Optional[StaffRecord]:
        return mock_db.staff_by_id(staff_id)

    def list(self) -> List[StaffRecord]:
        return list(mock_db.STAFF)


# ---------------------------------------------------------------------------
# 聚合入口 + 模块级单例
# ---------------------------------------------------------------------------
class Repositories:
    def __init__(self) -> None:
        self.elder: ElderRepository = MockElderRepository()
        self.health: HealthRepository = MockHealthRepository()
        self.activity: ActivityRepository = MockActivityRepository()
        self.alert_event: AlertEventRepository = MockAlertEventRepository()
        self.work_order: WorkOrderRepository = MockWorkOrderRepository()
        self.care: CareRepository = MockCareRepository()
        self.staff: StaffRepository = MockStaffRepository()


repos = Repositories()

__all__ = [
    "ElderRepository", "HealthRepository", "ActivityRepository",
    "AlertEventRepository", "WorkOrderRepository", "CareRepository", "StaffRepository",
    "MockElderRepository", "MockHealthRepository", "MockActivityRepository",
    "MockAlertEventRepository", "MockWorkOrderRepository",
    "MockCareRepository", "MockStaffRepository",
    "Repositories", "repos",
]
