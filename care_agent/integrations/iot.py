"""外部数据接入：IoT 设备平台。

PDF 知识与数据层的「外部数据：IoT设备平台」。
典型来源：离床感应垫、毫米波雷达、智能手环、血压计。
接入后数据写入健康档案，供规则引擎评估 —— 这里只做适配，不做业务判断。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List

from ..config import settings
from ..schemas.common import Source, now_iso


@dataclass
class IotEvent:
    """IoT 平台上报的原始事件。"""

    elder_id: str
    device_id: str
    event_type: str          # out_of_bed / fall / vital_sign / door_open
    ts: str
    payload: Dict[str, Any]


class IotAdapter(ABC):
    @abstractmethod
    def fetch_events(self, elder_id: str, hours: int = 24) -> List[IotEvent]: ...

    @abstractmethod
    def to_metric(self, event: IotEvent) -> Dict[str, Any]:
        """把 IoT 事件映射成健康档案可存的结构。"""


class MockIotAdapter(IotAdapter):
    """演示用：返回固定的离床事件，用于验证"夜间离床次数"规则。"""

    def fetch_events(self, elder_id: str, hours: int = 24) -> List[IotEvent]:
        if not settings.enabled("iot_binding"):
            return []
        return [
            IotEvent(elder_id, "BED-302", "out_of_bed",
                     "2026-10-27T02:15:00+08:00", {"duration_min": 6}),
            IotEvent(elder_id, "BED-302", "out_of_bed",
                     "2026-10-27T04:40:00+08:00", {"duration_min": 3}),
        ]

    def to_metric(self, event: IotEvent) -> Dict[str, Any]:
        return {
            "elder_id": event.elder_id,
            "metric": "sleep",
            "ts": event.ts,
            "value": {"night_out_of_bed": 1},
            "source_system": "IoT设备平台",
        }


class IotSource:
    """给安全治理层用的数据来源标记。"""

    @staticmethod
    def source() -> Source:
        return Source(doc_id="IOT", title="IoT 设备平台", doc_type="实时数据",
                      data_system="IoT设备平台", captured_at=now_iso())


def build_adapter() -> IotAdapter:
    # 生产：接厂商平台 HTTP/MQTT；当前统一走 Mock
    return MockIotAdapter()
