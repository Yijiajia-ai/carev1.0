"""接口 5 / 6：活动查询接口 + 活动报名取消接口。

查询返回：活动名称 / 时间 / 地点 / 名额 / 报名状态 / 适老提示。
写操作必须记录：操作人、操作时间、操作原因（PDF 硬要求）。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class ActivityQuery:
    date: str = ""              # 2026-10-27
    building: str = ""          # A栋
    activity_type: str = ""     # 手工课
    elder_id: Optional[str] = None   # 传了就带上该老人的报名状态

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ActivityItem:
    activity_id: str            # ACT20261027003
    name: str
    start_time: str
    end_time: str
    location: str
    capacity: int
    enrolled: int
    registered: bool = False    # 该老人是否已报名
    checked_in: bool = False
    # 适老提示：只描述活动强度与注意事项，不做"能不能参加"的判定
    elder_hint: str = ""
    intensity: str = "low"      # low / medium / high

    @property
    def seats_left(self) -> int:
        return max(self.capacity - self.enrolled, 0)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["seats_left"] = self.seats_left
        return d


@dataclass
class ActivityResponse:
    activities: List[ActivityItem] = field(default_factory=list)
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"activities": [a.to_dict() for a in self.activities], "message": self.message}


@dataclass
class ActivityActionRequest:
    elder_id: str
    activity_id: str
    action: str                 # register / cancel / checkin
    operator_role: str = "caregiver"
    operator_id: str = ""
    reason: str = ""            # 操作原因，写操作必填（审计要求）

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ActivityActionResponse:
    success: bool
    activity_id: str
    action: str
    operator_id: str = ""
    operated_at: str = ""
    reason: str = ""
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
