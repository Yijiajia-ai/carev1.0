"""外部数据接入：排班系统。

PDF「外部数据：排班系统」。
用途：
1. 决定预警工单指派给谁（当班护理师）；
2. 判断"今天谁负责 A 栋"，用于权限与通知。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Optional


@dataclass
class Shift:
    staff_id: str
    staff_name: str
    area: str
    date: str
    shift: str          # day / night


class SchedulingAdapter(ABC):
    @abstractmethod
    def on_duty(self, area: str, date: str) -> List[Shift]: ...

    @abstractmethod
    def assignee_for(self, area: str, date: str, prefer: str = "day") -> Optional[Shift]: ...


class MockSchedulingAdapter(SchedulingAdapter):
    """演示用班表。生产替换为排班系统 API。"""

    _TABLE = [
        Shift("CG1001", "小刘", "A栋", "2026-10-27", "day"),
        Shift("CG1002", "小陈", "A栋", "2026-10-27", "night"),
        Shift("CG1002", "小陈", "B栋", "2026-10-27", "day"),
    ]

    def on_duty(self, area: str, date: str) -> List[Shift]:
        return [s for s in self._TABLE if s.area == area and s.date == date]

    def assignee_for(self, area: str, date: str,
                     prefer: str = "day") -> Optional[Shift]:
        shifts = self.on_duty(area, date)
        for s in shifts:
            if s.shift == prefer:
                return s
        return shifts[0] if shifts else None


def build_adapter() -> SchedulingAdapter:
    return MockSchedulingAdapter()
