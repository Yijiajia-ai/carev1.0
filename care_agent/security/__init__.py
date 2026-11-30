"""安全治理层：角色权限 / 敏感转人工 / 审计 / 隐私隔离。"""

from .audit import AuditLogger, audit_logger, digest
from .privacy import filter_health_for_role, mask_name, mask_phone, strip_pii
from .rbac import (
    FAMILY_BINDINGS,
    ROLE_CAPABILITIES,
    WRITE_ALLOWED_ROLES,
    build_scope,
    check_capability,
    check_elder_access,
)
from .sensitive import (
    detect_sensitive_action,
    human_review_reason,
    is_medical_judgement,
    requires_human_review,
)
from .auth import (
    TokenError,
    accessible_elder_ids,
    authenticate,
    create_access_token,
    decode_access_token,
    login,
    user_from_token,
)

__all__ = [
    "TokenError", "accessible_elder_ids", "authenticate", "create_access_token",
    "decode_access_token", "login", "user_from_token",
    "AuditLogger", "audit_logger", "digest",
    "filter_health_for_role", "mask_name", "mask_phone", "strip_pii",
    "FAMILY_BINDINGS", "ROLE_CAPABILITIES", "WRITE_ALLOWED_ROLES",
    "build_scope", "check_capability", "check_elder_access",
    "detect_sensitive_action", "human_review_reason",
    "is_medical_judgement", "requires_human_review",
]
