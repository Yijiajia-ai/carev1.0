"""角色权限（RBAC）。

严格按 PDF「权限模型」表实现：角色 → 可访问范围 → 能力点。
编排层只调用 PermissionScope.has()，不关心角色名字，
后续新增角色或调整范围只改这里一张表。
"""

from __future__ import annotations

from typing import Dict, List, Optional

from ..schemas.common import Capability as C
from ..schemas.common import PermissionScope, Role

# 五个角色的能力集合，逐条对齐 PDF 表格
ROLE_CAPABILITIES: Dict[Role, List[C]] = {
    # 护理师：负责区域老人的健康数据、护理记录、活动报名、预警处理
    Role.CAREGIVER: [
        C.KNOWLEDGE_READ,
        C.HEALTH_READ,
        C.CARE_RECORD_READ,
        C.ACTIVITY_READ,
        C.ACTIVITY_REGISTER,
        C.ALERT_READ,
        C.ALERT_HANDLE,
        C.WORKORDER_READ,
    ],
    # 运营人员：活动日历、报名统计、签到数据、工单数据
    Role.OPERATOR: [
        C.KNOWLEDGE_READ,
        C.ACTIVITY_READ,
        C.ACTIVITY_STATS_READ,
        C.WORKORDER_READ,
    ],
    # 家属：已授权老人的活动参与、护理摘要、非敏感健康提示
    Role.FAMILY: [
        C.KNOWLEDGE_READ,
        C.ACTIVITY_READ,
        C.HEALTH_HINT_READ,
    ],
    # 老人：本人活动查询、本人报名、本人签到
    Role.ELDER: [
        C.ACTIVITY_READ,
        C.ACTIVITY_REGISTER,
    ],
    # 管理员：全量数据、权限配置、审计日志
    Role.ADMIN: [c for c in C] + [C.PERMISSION_CONFIG],
}

# 只有这些角色可以发起写操作（报名/取消/签到）
WRITE_ALLOWED_ROLES = {Role.CAREGIVER, Role.ELDER, Role.ADMIN}

# 允许家属访问的老人绑定关系，生产环境从授权表读取
FAMILY_BINDINGS: Dict[str, List[str]] = {
    "F001": ["E20261027001"],
    "F002": ["E20261027001"],
}


def build_scope(actor_id: str, role: Role,
                allowed_elders: Optional[List[str]] = None,
                allowed_areas: Optional[List[str]] = None) -> PermissionScope:
    """根据登录态构造权限上下文。

    家属/老人默认只能访问"自己绑定/本人"的老人，
    护理师默认按负责区域（A栋）授权 —— 这是 PDF 的"隐私隔离"要求。
    """
    caps = list(ROLE_CAPABILITIES.get(role, []))

    if allowed_elders is None:
        if role is Role.FAMILY:
            allowed_elders = FAMILY_BINDINGS.get(actor_id, [])
        elif role is Role.ELDER:
            allowed_elders = [actor_id]          # 老人端 actor_id 即 elder_id
        elif role is Role.ADMIN:
            allowed_elders = ["*"]
        else:
            allowed_elders = []

    if allowed_areas is None:
        allowed_areas = ["*"] if role in (Role.ADMIN, Role.OPERATOR) else ["A栋"]

    return PermissionScope(
        actor_id=actor_id,
        role=role,
        capabilities=caps,
        allowed_elders=allowed_elders,
        allowed_areas=allowed_areas,
    )


def check_elder_access(scope: PermissionScope, elder_id: str,
                       area: Optional[str] = None) -> tuple[bool, str]:
    """老人维度访问校验，返回 (是否通过, 原因)。

    家属再额外校验一次绑定关系，防止 token 被伪造后越权。
    """
    if scope.role is Role.FAMILY:
        # 优先采用登录态注入的三表联查结果；旧入口回退到内置绑定表
        bound = scope.allowed_elders if scope.allowed_elders is not None \
            else FAMILY_BINDINGS.get(scope.actor_id, [])
        if "*" in bound or elder_id in bound:
            return True, ""
        return False, f"家属 {scope.actor_id} 未获授权访问老人 {elder_id}"
    if scope.can_access_elder(elder_id, area):
        return True, ""
    return False, f"{scope.role.value} 无权访问老人 {elder_id}（区域 {area or '未知'}）"


def check_capability(scope: PermissionScope, cap: C) -> tuple[bool, str]:
    if scope.role is Role.ADMIN:
        return True, ""
    if scope.has(cap):
        return True, ""
    return False, f"{scope.role.value} 缺少能力 {cap.value}"
