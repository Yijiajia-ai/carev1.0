"""外部数据接入层：IoT 设备平台 / HIS·养老SaaS / 排班系统。

本层只做"协议与字段映射"，不做业务判断。
所有写回（护理记录回流、档案变更）都必须经过安全治理层审批。
"""

from .his_saas import HisAdapter, MockHisAdapter, SyncPolicy, build_adapter as build_his
from .iot import IotAdapter, IotEvent, MockIotAdapter, build_adapter as build_iot
from .scheduling import (
    MockSchedulingAdapter,
    SchedulingAdapter,
    Shift,
    build_adapter as build_scheduling,
)

__all__ = [
    "HisAdapter", "MockHisAdapter", "SyncPolicy", "build_his",
    "IotAdapter", "IotEvent", "MockIotAdapter", "build_iot",
    "SchedulingAdapter", "MockSchedulingAdapter", "Shift", "build_scheduling",
]
