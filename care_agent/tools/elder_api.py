"""工具 1：老人档案查询。

所有智能体的前置依赖 —— PDF 说这个接口"用于所有智能体做身份校验和数据关联"。
身份 → 护理等级 → 风险标签 → 授权家属，后续所有判断都基于这份档案。
"""

from __future__ import annotations

from ..data import repos
from ..schemas.common import Capability
from ..schemas.elder import ElderProfile, ElderProfileResponse
from .base import ToolContext, ToolSpec, tool_registry


def get_elder_profile(ctx: ToolContext, elder_id: str, **_: object) -> ElderProfileResponse:
    row = repos.elder.get(elder_id)
    if not row:
        return ElderProfileResponse(found=False, message=f"未找到老人档案 {elder_id}")
    profile = ElderProfile(
        elder_id=row["elder_id"],
        name=row["name"],
        room=row["room"],
        care_level=row["care_level"],
        risk_tags=list(row.get("risk_tags", [])),
        authorized_family=list(row.get("authorized_family", [])),
        building=row.get("building", ""),
        age=row.get("age"),
        notes=row.get("notes", ""),
    )
    return ElderProfileResponse(found=True, profile=profile)


def register() -> None:
    tool_registry.register(ToolSpec(
        name="get_elder_profile",
        description="按 elder_id 查询老人档案：姓名、房间、护理等级、风险标签、授权家属。",
        handler=get_elder_profile,
        # 档案本身不含体征，护理知识问答等角色也需要读，故不额外设卡；
        # 真正的数据边界在具体的健康/活动工具上。
        capability=None,
    ))
