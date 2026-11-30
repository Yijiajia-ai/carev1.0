"""接口 1：老人档案接口。

PDF 明确：用于所有智能体做身份校验和数据关联。
字段严格对齐 PDF 中的示例 JSON。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class ElderProfile:
    elder_id: str                              # E20261027001
    name: str                                  # 李奶奶
    room: str                                  # 302
    care_level: str                            # 二级照护
    risk_tags: List[str] = field(default_factory=list)      # ["跌倒风险", "高血压"]
    authorized_family: List[str] = field(default_factory=list)  # ["F001", "F002"]
    building: str = "A栋"                       # 用于区域级权限过滤
    age: Optional[int] = None
    notes: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ElderProfileQuery:
    elder_id: str


@dataclass
class ElderProfileResponse:
    """档案接口的返回。找不到时 found=False，由编排层决定是否转人工。"""

    found: bool
    profile: Optional[ElderProfile] = None
    message: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "found": self.found,
            "profile": self.profile.to_dict() if self.profile else None,
            "message": self.message,
        }
