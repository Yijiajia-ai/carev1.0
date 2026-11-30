"""隐私隔离。

两类隔离：
1) 老人维度：家属只能看到已授权老人，老人只能看自己（在 rbac 里校验）。
2) 字段维度：不同角色可见的健康指标不同 —— 家属只拿"非敏感健康提示"，
   不返回原始血压/血糖数值与护理记录原文。

字段分级是硬编码的常量表，新增指标必须显式声明敏感级别，
避免"默认全可见"导致的越权。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..schemas.common import Capability, PermissionScope, Role
from ..schemas.health import HealthResponse

# 健康指标敏感级别：raw 只能护理师/管理员看，hint 可对家属做提示
METRIC_SENSITIVITY: Dict[str, str] = {
    "blood_pressure": "raw",
    "heart_rate": "raw",
    "blood_glucose": "raw",
    "sleep": "hint",
    "medication": "hint",
    "activity_participation": "hint",   # 活动参与回流档案后的社交活跃度
}

# 家属可见的提示文案模板：只说"有没有需要注意的"，不给数值，
# 也不替护理师下"正常/异常"的结论（措辞保持中性，避免与实际记录冲突）
_HINT_TEMPLATE = {
    "blood_pressure": "近期血压情况已记录，建议关注",
    "heart_rate": "近期心率情况已记录，建议关注",
    "blood_glucose": "近期血糖情况已记录，建议关注",
    "sleep": "近期睡眠情况已记录",
    "medication": "用药情况已记录，详情请咨询责任护理师",
}


def mask_name(name: str) -> str:
    """姓名脱敏：李奶奶 → 李**。用于运营端统计类导出。"""
    if not name:
        return ""
    if len(name) <= 1:
        return name
    return name[0] + "*" * (len(name) - 1)


def mask_phone(phone: str) -> str:
    if not phone or len(phone) < 7:
        return phone
    return phone[:3] + "****" + phone[-4:]


def filter_health_for_role(resp: HealthResponse,
                           scope: PermissionScope) -> Dict[str, Any]:
    """按角色裁剪健康数据返回体。

    家属：只返回趋势性提示 + 数据时间，不含原始数值/时间序列。
    老人：本人可看，但同样不做异常结论，只给提示。
    护理师/管理员：完整时间序列。
    """
    role = scope.role
    if role in (Role.CAREGIVER, Role.ADMIN):
        return resp.to_dict()

    if scope.has(Capability.HEALTH_HINT_READ) or role is Role.ELDER:
        hints: List[str] = []
        for m in resp.metrics:
            if METRIC_SENSITIVITY.get(m) == "hint" or role is Role.ELDER:
                hints.append(_HINT_TEMPLATE.get(m, f"{m} 已记录"))
        return {
            "elder_id": resp.elder_id,
            "metrics": resp.metrics,
            "hints": hints,
            "abnormal_flags": [],          # 异常标记对家属隐藏，统一走护理师复核
            "data_as_of": resp.data_as_of,
            "sources": resp.sources,
            "masked": True,
            "message": "已按家属权限展示健康提示，具体数值请咨询责任护理师",
        }

    return {
        "elder_id": resp.elder_id,
        "metrics": [],
        "masked": True,
        "message": "当前角色无权查看健康数据",
    }


def strip_pii(payload: Dict[str, Any]) -> Dict[str, Any]:
    """推送/日志前的兜底脱敏，去掉常见 PII 字段。"""
    blocked = {"id_card", "phone", "address", "medical_record_no"}
    return {k: v for k, v in payload.items() if k not in blocked}
