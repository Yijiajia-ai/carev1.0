"""统一数据契约（对应 PDF「统一数据与接口设计」的六个接口）。"""

from .common import (
    AnswerBlock,
    AuditRecord,
    Capability,
    HumanReviewTicket,
    Intent,
    PermissionScope,
    Role,
    SensitiveAction,
    Source,
    new_id,
    now_iso,
)
from .elder import ElderProfile, ElderProfileQuery, ElderProfileResponse
from .knowledge import KnowledgeChunk, KnowledgeQuery, KnowledgeResponse
from .health import HealthQuery, HealthResponse, MetricPoint, MetricSeries
from .alert import AlertEvalRequest, AlertEvalResponse, AlertResult
from .activity import (
    ActivityActionRequest,
    ActivityActionResponse,
    ActivityItem,
    ActivityQuery,
    ActivityResponse,
)

__all__ = [
    "AnswerBlock", "AuditRecord", "Capability", "HumanReviewTicket", "Intent",
    "PermissionScope", "Role", "SensitiveAction", "Source", "new_id", "now_iso",
    "ElderProfile", "ElderProfileQuery", "ElderProfileResponse",
    "KnowledgeChunk", "KnowledgeQuery", "KnowledgeResponse",
    "HealthQuery", "HealthResponse", "MetricPoint", "MetricSeries",
    "AlertEvalRequest", "AlertEvalResponse", "AlertResult",
    "ActivityActionRequest", "ActivityActionResponse", "ActivityItem",
    "ActivityQuery", "ActivityResponse",
]
