"""外部数据接入：HIS / 养老 SaaS。

PDF「外部数据：HIS/养老SaaS」。
机构里老人档案、护理记录、医嘱通常已经在某个 SaaS 里，
本系统不重复建设主数据，只做只读同步 + 必要回写。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class HisAdapter(ABC):
    """只读为主，写操作（护理等级变更、医嘱）必须走 OA 审批。"""

    @abstractmethod
    def fetch_elder(self, elder_id: str) -> Optional[Dict[str, Any]]: ...

    @abstractmethod
    def fetch_care_records(self, elder_id: str, limit: int = 20) -> List[Dict[str, Any]]: ...

    @abstractmethod
    def push_care_note(self, elder_id: str, note: str) -> bool:
        """回写护理记录（如活动参与回流档案）。"""


class MockHisAdapter(HisAdapter):
    """演示用：复用本地 mock 库，模拟 SaaS 已存在的数据。"""

    def fetch_elder(self, elder_id: str) -> Optional[Dict[str, Any]]:
        from ..data import mock_db
        return mock_db.elder_by_id(elder_id)

    def fetch_care_records(self, elder_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        from ..data import mock_db
        rows = [r for r in mock_db.CARE_RECORDS if r.elder_id == elder_id]
        return [r.__dict__ for r in rows[:limit]]

    def push_care_note(self, elder_id: str, note: str) -> bool:
        # 生产：POST 到 SaaS 开放接口；此处仅返回成功，避免骨架阶段产生副作用
        return True


class SyncPolicy:
    """同步策略：档案每日全量、体征准实时、护理记录增量。"""

    ELDER_INTERVAL_MIN = 24 * 60
    VITAL_INTERVAL_MIN = 5
    CARE_RECORD_INTERVAL_MIN = 30


def build_adapter() -> HisAdapter:
    return MockHisAdapter()
