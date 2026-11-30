"""养老智能体 v1.0 —— 一个编排层 + 四个子智能体 + 一体化知识与数据层 + 安全治理层。

对外用法：

    from care_agent import handle
    from care_agent.schemas.common import Role

    result = handle("李奶奶今天适合外出活动吗",
                    actor_id="CG1001", role=Role.CAREGIVER,
                    elder_id="E20261027001")
    print(result["text"])

分层的直接体现：
- care_agent.channels      交互层
- care_agent.orchestration 智能体编排层
- care_agent.subagents     子智能体层
- care_agent.knowledge / data  知识与数据层
- care_agent.security      安全治理层
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from .schemas.common import PermissionScope, Role
from .security.rbac import build_scope

__version__ = "1.0.0"
__all__ = ["handle", "build_scope", "Role", "PermissionScope", "create_app"]


def handle(query: str, actor_id: str, role: Role,
           elder_id: Optional[str] = None,
           channel: str = "backend") -> Dict[str, Any]:
    """一行调用完整链路（便捷入口，等价于 gateway.handle）。"""
    from .channels import gateway
    from .channels.base import InboundMessage

    return gateway.handle(InboundMessage(
        channel=channel, user_id=actor_id, text=query,
        elder_id=elder_id, role=role,
    ))


def create_app():
    """可选的 FastAPI 服务封装（实现在 care_agent.api，延迟导入）。

    未安装 fastapi 时抛 ImportError，不影响核心库用法。
    端点设计与 PDF 的六个业务接口一一对应，便于先联调再替换实现。
    """
    try:
        from .api import create_app as _build
    except ImportError as exc:  # pragma: no cover
        raise ImportError("需要 `pip install fastapi uvicorn pydantic`") from exc
    return _build()
