"""接口 3：健康数据查询接口。

PDF 要求返回：指标列表 / 时间序列 / 异常标记 / 数据来源和时间戳。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class HealthQuery:
    elder_id: str
    # ["blood_pressure", "heart_rate", "sleep", "medication"]
    metrics: List[str] = field(default_factory=list)
    start_date: str = ""     # 2026-10-20
    end_date: str = ""       # 2026-10-27

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MetricPoint:
    ts: str
    value: Any            # 数值或 {"systolic":160,"diastolic":95}
    unit: str = ""
    flag: str = "normal"  # normal / high / low / missing
    source_system: str = "养老SaaS"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MetricSeries:
    metric: str
    label: str
    points: List[MetricPoint] = field(default_factory=list)
    abnormal: bool = False          # 时间窗内是否存在异常标记
    trend: str = "flat"             # up / down / flat（供趋势摘要使用）

    def to_dict(self) -> Dict[str, Any]:
        return {**asdict(self), "points": [p.to_dict() for p in self.points]}


@dataclass
class HealthResponse:
    elder_id: str
    metrics: List[str] = field(default_factory=list)     # 实际命中的指标列表
    series: List[MetricSeries] = field(default_factory=list)
    abnormal_flags: List[str] = field(default_factory=list)
    data_as_of: Optional[str] = None                     # 数据时间戳
    sources: List[Dict[str, str]] = field(default_factory=list)
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "elder_id": self.elder_id,
            "metrics": self.metrics,
            "series": [s.to_dict() for s in self.series],
            "abnormal_flags": self.abnormal_flags,
            "data_as_of": self.data_as_of,
            "sources": self.sources,
            "message": self.message,
        }
