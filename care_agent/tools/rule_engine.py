"""预警规则引擎。

PDF 里「异常预警转人工」的关键工具是"规则引擎、预警推送、工单创建"。
本文件只做规则判定，产出 AlertResult 列表 —— **不产出诊断结论**。
输出统一带 need_human=True，交给 human_review 节点生成待确认任务。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..config import settings
from ..data.models import HealthRecord
from ..schemas.alert import AlertResult


class RuleEngine:
    """体征规则集。每条规则的输入是某老人的体征序列，输出 0~1 条预警。"""

    def __init__(self) -> None:
        self.cfg = settings.alert

    # -- 单条规则 ---------------------------------------------------------
    def rule_bp_high(self, records: List[HealthRecord]) -> Optional[AlertResult]:
        """连续 N 次收缩压超过阈值。"""
        bp = [r for r in records if r.metric == "blood_pressure"
              and isinstance(r.value, dict)]
        bp = sorted(bp, key=lambda r: r.ts)[-self.cfg.bp_consecutive_times:]
        if len(bp) < self.cfg.bp_consecutive_times:
            return None
        if not all(r.value.get("systolic", 0) > self.cfg.bp_systolic_high for r in bp):
            return None
        peak = max(r.value.get("systolic", 0) for r in bp)
        return AlertResult(
            alert_type="blood_pressure_high",
            level="medium" if peak < 180 else "high",
            trigger_rule=f"连续{self.cfg.bp_consecutive_times}次收缩压>"
                         f"{self.cfg.bp_systolic_high}",
            suggested_action="通知责任护理师复核",
            evidence={"systolic_values": [r.value.get("systolic") for r in bp],
                      "timestamps": [r.ts for r in bp]},
            data_as_of=bp[-1].ts,
        )

    def rule_hr_abnormal(self, records: List[HealthRecord]) -> Optional[AlertResult]:
        hr = [r for r in records if r.metric == "heart_rate"
              and isinstance(r.value, (int, float))]
        if not hr:
            return None
        last = max(hr, key=lambda r: r.ts)
        v = float(last.value)
        if v > self.cfg.hr_high:
            return AlertResult("heart_rate_high", "medium",
                               f"心率>{self.cfg.hr_high}", "通知责任护理师复核",
                               evidence={"heart_rate": v}, data_as_of=last.ts)
        if v < self.cfg.hr_low:
            return AlertResult("heart_rate_low", "medium",
                               f"心率<{self.cfg.hr_low}", "通知责任护理师复核",
                               evidence={"heart_rate": v}, data_as_of=last.ts)
        return None

    def rule_night_wandering(self, records: List[HealthRecord]) -> Optional[AlertResult]:
        """夜间离床次数超标 —— 跌倒风险的前置信号。"""
        sleep = [r for r in records if r.metric == "sleep"
                 and isinstance(r.value, dict)]
        if not sleep:
            return None
        last = max(sleep, key=lambda r: r.ts)
        times = last.value.get("night_out_of_bed", 0)
        if times >= self.cfg.night_wandering_count:
            return AlertResult(
                "night_out_of_bed_high", "medium",
                f"夜间离床次数≥{self.cfg.night_wandering_count}",
                "通知护理师加强夜间巡视，评估跌倒风险",
                evidence={"night_out_of_bed": times}, data_as_of=last.ts,
            )
        return None

    def rule_medication_skip(self, records: List[HealthRecord]) -> Optional[AlertResult]:
        med = [r for r in records if r.metric == "medication"
               and isinstance(r.value, dict)]
        if not med:
            return None
        last = max(med, key=lambda r: r.ts)
        skipped = last.value.get("skipped_days", 0)
        if skipped >= self.cfg.medication_skip_days:
            return AlertResult(
                "medication_skip", "medium",
                f"连续漏服药≥{self.cfg.medication_skip_days}天",
                "电话提醒并通知责任护理师核查用药执行",
                evidence={"skipped_days": skipped}, data_as_of=last.ts,
            )
        return None

    # -- 批量评估 ---------------------------------------------------------
    def evaluate(self, records: List[HealthRecord]) -> List[AlertResult]:
        results: List[AlertResult] = []
        for fn in (self.rule_bp_high, self.rule_hr_abnormal,
                   self.rule_night_wandering, self.rule_medication_skip):
            try:
                r = fn(records)
            except Exception:
                # 单条规则异常不影响其它规则
                r = None
            if r:
                results.append(r)
        return results


def suspend_registration(alerts: List[AlertResult]) -> bool:
    """预警触发时是否暂停自动报名（PDF「异常预警 + 活动查询」联动）。

    中高风险预警一律暂停自动报名，改为人工确认。
    """
    return any(a.level in ("medium", "high") for a in alerts)
