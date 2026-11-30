"""公共契约：角色、权限范围、来源溯源、审计记录、人工复核工单。

设计说明
--------
本文件是整个系统唯一的"词汇表"。四个子智能体共享同一套角色、来源、
审计结构，避免各智能体各自定义一套，导致编排层无法统一做权限校验与溯源。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# 角色：对齐 PDF「权限模型」表的五个角色
# ---------------------------------------------------------------------------
class Role(str, Enum):
    CAREGIVER = "caregiver"   # 护理师
    OPERATOR = "operator"     # 运营人员
    FAMILY = "family"         # 家属
    ELDER = "elder"           # 老人
    ADMIN = "admin"           # 管理员


# ---------------------------------------------------------------------------
# 能力点：权限校验的最小粒度。节点只认能力，不认角色名，
# 角色到能力的映射集中在 security/rbac.py，便于后续调整而不用改业务代码。
# ---------------------------------------------------------------------------
class Capability(str, Enum):
    KNOWLEDGE_READ = "knowledge:read"          # 护理知识问答
    HEALTH_READ = "health:read"                # 健康数据查询（含敏感指标）
    HEALTH_HINT_READ = "health:hint_read"      # 仅非敏感健康提示（家属）
    CARE_RECORD_READ = "care_record:read"      # 护理记录
    ACTIVITY_READ = "activity:read"            # 活动日历查询
    ACTIVITY_REGISTER = "activity:register"    # 活动报名/取消/签到
    ACTIVITY_STATS_READ = "activity:stats_read"  # 报名统计、签到数据
    ALERT_HANDLE = "alert:handle"              # 预警处理
    ALERT_READ = "alert:read"                  # 预警查看
    WORKORDER_READ = "workorder:read"          # 工单数据
    AUDIT_READ = "audit:read"                  # 审计日志
    PERMISSION_CONFIG = "permission:config"    # 权限配置


# ---------------------------------------------------------------------------
# 意图：编排层 intent_router 的枚举输出
# ---------------------------------------------------------------------------
class Intent(str, Enum):
    KNOWLEDGE_QA = "knowledge_qa"      # 护理知识问答
    HEALTH_QUERY = "health_query"      # 健康数据查询
    ALERT_EVAL = "alert_eval"          # 异常预警
    ACTIVITY_QUERY = "activity_query"  # 日常活动查询
    ACTION = "action"                  # 报名/取消/签到等写操作
    UNKNOWN = "unknown"                # 无法识别 → 转人工


# ---------------------------------------------------------------------------
# 敏感操作：PDF 明确"不能由智能体单独决定"的五类
# ---------------------------------------------------------------------------
class SensitiveAction(str, Enum):
    CARE_LEVEL_CHANGE = "care_level_change"              # 护理等级变更
    MEDICATION_ADJUST = "medication_adjust"              # 用药调整
    FAMILY_NOTIFICATION = "family_notification"          # 家属重大通知
    HOSPITAL_REFERRAL = "hospital_referral"              # 送医建议
    ACTIVITY_FITNESS_JUDGEMENT = "activity_fitness_judgement"  # 活动适老判定


@dataclass
class PermissionScope:
    """一次请求的权限上下文。

    由 channels 层根据登录态构造，编排层 permission_check 节点消费。
    """

    actor_id: str
    role: Role
    capabilities: List[Capability] = field(default_factory=list)
    # 可访问的老人集合；"*" 表示全量（管理员）。区域级授权用 "area:A栋" 这类标签。
    allowed_elders: List[str] = field(default_factory=lambda: ["*"])
    # 可访问的区域标签，供护理师按负责区域过滤
    allowed_areas: List[str] = field(default_factory=lambda: ["*"])

    def has(self, cap: Capability) -> bool:
        return cap in self.capabilities

    def can_access_elder(self, elder_id: str, area: Optional[str] = None) -> bool:
        if "*" in self.allowed_elders:
            return True
        if elder_id in self.allowed_elders:
            return True
        if area and area in self.allowed_areas:
            return True
        return False

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["role"] = self.role.value
        d["capabilities"] = [c.value for c in self.capabilities]
        return d


# ---------------------------------------------------------------------------
# 溯源：每条结论都要能指回原文，这是安全治理层「回答溯源」的载体
# ---------------------------------------------------------------------------
@dataclass
class Source:
    doc_id: str
    title: str
    doc_type: str                      # 护理SOP / 应急预案 / 培训材料 / 机构制度 / 活动规则
    snippet: str = ""
    score: float = 0.0
    page: Optional[int] = None
    # 数据类来源（非文档）用这两个字段记录数据来源系统与时间戳
    data_system: Optional[str] = None   # IoT平台 / HIS / 养老SaaS / 排班系统
    captured_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class HumanReviewTicket:
    """转人工工单。预警不直接下诊断，只生成待确认任务 —— 就落在这个结构里。"""

    ticket_id: str
    reason: str
    sensitive_action: Optional[SensitiveAction] = None
    payload: Dict[str, Any] = field(default_factory=dict)
    assignee_role: Role = Role.CAREGIVER
    created_at: str = field(default_factory=lambda: _now())
    status: str = "pending"   # pending / accepted / rejected

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["sensitive_action"] = self.sensitive_action.value if self.sensitive_action else None
        d["assignee_role"] = self.assignee_role.value
        return d


@dataclass
class AuditRecord:
    """审计日志：保留提问、调用工具、返回结果、人工干预记录（PDF 要求）。"""

    trace_id: str
    actor_id: str
    role: Role
    stage: str                 # 节点名，如 intent_router
    action: str
    tool: Optional[str] = None
    params: Dict[str, Any] = field(default_factory=dict)
    result_digest: str = ""
    elder_id: Optional[str] = None
    human_intervention: bool = False
    created_at: str = field(default_factory=lambda: _now())

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["role"] = self.role.value
        return d


@dataclass
class AnswerBlock:
    """最终回复的结构化形态。

    编排层 response_formatter 节点产出，交互层负责渲染成
    企业微信消息 / 小程序卡片 / 语音播报。
    """

    text: str
    sources: List[Source] = field(default_factory=list)
    data_as_of: Optional[str] = None          # 数据时间
    buttons: List[Dict[str, str]] = field(default_factory=list)  # 操作按钮
    need_human: bool = False
    review_ticket_id: Optional[str] = None
    risk_hint: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "sources": [s.to_dict() for s in self.sources],
            "data_as_of": self.data_as_of,
            "buttons": self.buttons,
            "need_human": self.need_human,
            "review_ticket_id": self.review_ticket_id,
            "risk_hint": self.risk_hint,
        }


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    """生成带前缀的短 ID，便于在审计日志里肉眼识别。"""
    return f"{prefix}{uuid.uuid4().hex[:10].upper()}"


def now_iso() -> str:
    return _now()
