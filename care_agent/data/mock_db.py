"""Mock 业务库。

作用：让整条链路在没有真实 HIS / 养老 SaaS 的情况下可跑通、可演示。
生产替换方式见 repositories.py 的 Repository 抽象：
把这里的 list 换成 SQL 查询，上层代码不需要改。

数据内容对齐 PDF 示例（李奶奶 E20261027001，302 房，二级照护，
风险标签 跌倒风险/高血压，授权家属 F001/F002）。
"""

from __future__ import annotations

from typing import Dict, List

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
# 老人档案
# ---------------------------------------------------------------------------
ELDERS: List[Dict] = [
    {
        "elder_id": "E20261027001",
        "name": "李奶奶",
        "age": 82,
        "room": "302",
        "building": "A栋",
        "care_level": "二级照护",
        "risk_tags": ["跌倒风险", "高血压"],
        "authorized_family": ["F001", "F002"],
        "notes": "行动能力基本自理，需辅助行走",
    },
    {
        "elder_id": "E20261027002",
        "name": "王爷爷",
        "age": 78,
        "room": "305",
        "building": "A栋",
        "care_level": "三级照护",
        "risk_tags": ["糖尿病"],
        "authorized_family": ["F003"],
        "notes": "需协助进食",
    },
    {
        "elder_id": "E20261027003",
        "name": "张奶奶",
        "age": 85,
        "room": "401",
        "building": "B栋",
        "care_level": "一级照护",
        "risk_tags": [],
        "authorized_family": ["F004"],
        "notes": "认知状况良好",
    },
]

# ---------------------------------------------------------------------------
# 健康档案：覆盖血压/心率/睡眠/用药四类指标
# 李奶奶近三日收缩压持续偏高，用于触发"连续3次收缩压>160"规则
# ---------------------------------------------------------------------------
HEALTH_RECORDS: List[HealthRecord] = [
    # 血压：李奶奶连续 3 次偏高（对应 PDF 的 trigger_rule 示例）
    HealthRecord("E20261027001", "blood_pressure", "2026-10-25T07:30:00+08:00",
                 {"systolic": 162, "diastolic": 94}, "mmHg", "high"),
    HealthRecord("E20261027001", "blood_pressure", "2026-10-26T07:30:00+08:00",
                 {"systolic": 165, "diastolic": 96}, "mmHg", "high"),
    HealthRecord("E20261027001", "blood_pressure", "2026-10-27T07:30:00+08:00",
                 {"systolic": 168, "diastolic": 98}, "mmHg", "high"),
    # 心率
    HealthRecord("E20261027001", "heart_rate", "2026-10-26T07:35:00+08:00", 82, "bpm"),
    HealthRecord("E20261027001", "heart_rate", "2026-10-27T07:35:00+08:00", 86, "bpm"),
    # 睡眠（夜间离床次数：用于跌倒与离床预警）
    HealthRecord("E20261027001", "sleep", "2026-10-26T06:00:00+08:00",
                 {"hours": 5.5, "night_wakeups": 4, "night_out_of_bed": 3}, "h", "low"),
    HealthRecord("E20261027001", "sleep", "2026-10-27T06:00:00+08:00",
                 {"hours": 6.0, "night_wakeups": 2, "night_out_of_bed": 1}, "h", "normal"),
    # 用药
    HealthRecord("E20261027001", "medication", "2026-10-26T08:00:00+08:00",
                 {"plan": "降压药 1 次/日", "taken": True, "skipped_days": 0}, ""),
    HealthRecord("E20261027001", "medication", "2026-10-27T08:00:00+08:00",
                 {"plan": "降压药 1 次/日", "taken": False, "skipped_days": 1}, "",
                 "missing"),
    # 王爷爷：血糖
    HealthRecord("E20261027002", "blood_glucose", "2026-10-27T07:00:00+08:00", 7.8,
                 "mmol/L", "high"),
    # 王爷爷：睡眠
    HealthRecord("E20261027002", "sleep", "2026-10-27T06:00:00+08:00",
                 {"hours": 7.0, "night_wakeups": 1, "night_out_of_bed": 0}, "h"),
]

# ---------------------------------------------------------------------------
# 护理记录
# ---------------------------------------------------------------------------
CARE_RECORDS: List[CareRecord] = [
    CareRecord("CR0001", "E20261027001", "CG1001",
               "昨日夜间巡视 2 次，老人自述入睡困难，已提醒睡前少饮水。",
               "2026-10-27T06:30:00+08:00", "handover"),
    CareRecord("CR0002", "E20261027001", "CG1001",
               "上午协助测量血压，收缩压 168，已记录并提示责任护理师复核。",
               "2026-10-27T08:00:00+08:00", "routine"),
]

# ---------------------------------------------------------------------------
# 活动日历
# ---------------------------------------------------------------------------
ACTIVITIES: List[ActivityRecord] = [
    ActivityRecord(
        "ACT20261027001", "手工课（剪纸）", "2026-10-27", "14:00", "15:30",
        "A栋活动室", "A栋", 20, "手工课", "low",
        rules=["需能独立坐稳 30 分钟", "可借助助行器参加", "需家属或护理师陪同为佳"],
        elder_hint="坐姿活动，强度低，建议有护理师在旁观察",
    ),
    ActivityRecord(
        "ACT20261027002", "康复操", "2026-10-27", "09:00", "09:40",
        "A栋康复区", "A栋", 15, "康复训练", "medium",
        rules=["需护理师评估行动能力", "血压异常当日不参加"],
        elder_hint="含站立与下肢活动，强度中等，血压异常时建议暂停",
    ),
    ActivityRecord(
        "ACT20261027003", "书法班", "2026-10-27", "15:10", "16:10",
        "A栋书画室", "A栋", 12, "书画", "low",
        rules=["可坐轮椅参加"],
        elder_hint="坐姿活动，强度低",
    ),
    ActivityRecord(
        "ACT20261027004", "集体生日会", "2026-10-28", "10:00", "11:00",
        "B栋多功能厅", "B栋", 50, "集体活动", "low",
        rules=["可轮椅参加"],
        elder_hint="集体活动，注意人流拥挤",
    ),
]

# ---------------------------------------------------------------------------
# 报名签到
# ---------------------------------------------------------------------------
ENROLLMENTS: List[EnrollmentRecord] = [
    EnrollmentRecord("ACT20261027001", "E20261027001", "registered",
                     "CG1001", "caregiver", "老人主动报名", "2026-10-26T10:00:00+08:00"),
    EnrollmentRecord("ACT20261027001", "E20261027002", "registered",
                     "CG1002", "caregiver", "家属代报名", "2026-10-26T11:00:00+08:00"),
]

# ---------------------------------------------------------------------------
# 工单 / 预警事件 / 员工
# ---------------------------------------------------------------------------
WORK_ORDERS: List[WorkOrderRecord] = []
ALERT_EVENTS: List[AlertEventRecord] = []

STAFF: List[StaffRecord] = [
    StaffRecord("CG1001", "小刘", "caregiver", ["A栋"]),
    StaffRecord("CG1002", "小陈", "caregiver", ["A栋", "B栋"]),
    StaffRecord("OP2001", "小赵", "operator", ["A栋", "B栋"]),
    StaffRecord("AD9001", "管理员", "admin", ["*"]),
]


def elder_by_id(elder_id: str):
    for e in ELDERS:
        if e["elder_id"] == elder_id:
            return e
    return None


def staff_by_id(staff_id: str):
    for s in STAFF:
        if s.staff_id == staff_id:
            return s
    return None
