"""工具 3：健康数据查询。

返回：指标列表 / 时间序列 / 异常标记 / 数据来源和时间戳。
趋势摘要在工具内算好，避免让 LLM 做数值比较（容易算错，且不可溯源）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..data import repos
from ..schemas.common import Capability, Source
from ..schemas.health import HealthQuery, HealthResponse, MetricPoint, MetricSeries
from .base import ToolContext, ToolSpec, tool_registry

METRIC_LABELS = {
    "blood_pressure": "血压",
    "heart_rate": "心率",
    "blood_glucose": "血糖",
    "sleep": "睡眠",
    "medication": "用药",
    "activity_participation": "活动参与",
}

DEFAULT_METRICS = ["blood_pressure", "heart_rate", "sleep", "medication"]

# 各指标"上升代表恶化"的方向，用于趋势摘要措辞
_HIGHER_IS_WORSE = {"blood_pressure", "heart_rate", "blood_glucose"}


def _numeric(value: Any) -> Optional[float]:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        if "systolic" in value:
            return float(value["systolic"])
        if "hours" in value:
            return float(value["hours"])
    return None


def _trend(points: List[MetricPoint]) -> str:
    nums = [n for n in (_numeric(p.value) for p in points) if n is not None]
    if len(nums) < 2:
        return "flat"
    delta = nums[-1] - nums[0]
    if abs(delta) < 1e-6:
        return "flat"
    return "up" if delta > 0 else "down"


def query_health(ctx: ToolContext, elder_id: str,
                 metrics: Optional[List[str]] = None,
                 start_date: str = "", end_date: str = "",
                 **_: object) -> HealthResponse:
    q = HealthQuery(elder_id=elder_id,
                    metrics=metrics or list(DEFAULT_METRICS),
                    start_date=start_date, end_date=end_date)
    records = repos.health.query(q.elder_id, q.metrics, q.start_date, q.end_date)
    if not records:
        return HealthResponse(elder_id=elder_id, message="所选区间无健康数据")

    grouped: Dict[str, List[MetricPoint]] = {}
    for r in records:
        grouped.setdefault(r.metric, []).append(MetricPoint(
            ts=r.ts, value=r.value, unit=r.unit, flag=r.flag,
            source_system=r.source_system,
        ))

    series: List[MetricSeries] = []
    abnormal: List[str] = []
    systems: Dict[str, str] = {}
    for metric, points in grouped.items():
        points.sort(key=lambda p: p.ts)
        is_abnormal = any(p.flag not in ("normal", "") for p in points)
        series.append(MetricSeries(
            metric=metric,
            label=METRIC_LABELS.get(metric, metric),
            points=points,
            abnormal=is_abnormal,
            trend=_trend(points),
        ))
        if is_abnormal:
            abnormal.append(metric)
        systems[points[-1].source_system] = points[-1].ts

    return HealthResponse(
        elder_id=elder_id,
        metrics=list(grouped.keys()),
        series=series,
        abnormal_flags=abnormal,
        data_as_of=max(r.ts for r in records),
        sources=[{"system": k, "captured_at": v} for k, v in systems.items()],
        message="ok",
    )


def trend_summary(resp: HealthResponse) -> str:
    """把结构化数据压成一句人话，供 response_formatter 使用。

    刻意不含"诊断"措辞：只说数据事实 + 波动方向。
    """
    if not resp.series:
        return resp.message or "无数据"

    parts: List[str] = []
    for s in resp.series:
        last = s.points[-1]
        val = last.value
        if s.metric == "medication" and isinstance(val, dict):
            text = "已按计划服药" if val.get("taken") else "今日未服药"
            if val.get("skipped_days"):
                text += f"（连续漏服 {val['skipped_days']} 天）"
        elif s.metric == "sleep" and isinstance(val, dict):
            text = f"睡眠{val.get('hours')}小时"
            if val.get("night_out_of_bed"):
                text += f"，夜间离床{val['night_out_of_bed']}次"
        elif isinstance(val, dict) and "systolic" in val:
            text = f"{s.label}{val['systolic']}/{val['diastolic']}mmHg"
        else:
            text = f"{s.label}{val}{last.unit}"

        if s.trend != "flat" and s.metric not in ("medication", "sleep"):
            worse = (s.trend == "up") == (s.metric in _HIGHER_IS_WORSE)
            text += "，较前升高" if s.trend == "up" else "，较前下降"
            if worse and s.abnormal:
                text += "（需关注）"
        elif s.abnormal and s.metric not in ("medication", "sleep"):
            text += "（有异常标记）"
        elif s.abnormal:
            text += "（已标记异常，供护理师复核）"
        parts.append(text)
    return "；".join(parts)


def register() -> None:
    tool_registry.register(ToolSpec(
        name="query_health",
        description="查询老人健康数据（血压/心率/血糖/睡眠/用药），返回时间序列、"
                    "异常标记、趋势与数据来源时间。",
        handler=query_health,
        # 家属持有 HEALTH_HINT_READ 也可调用，返回体由 privacy 层裁剪为提示语
        capability=(Capability.HEALTH_READ, Capability.HEALTH_HINT_READ),
    ))
