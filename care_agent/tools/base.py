"""工具层基础设施：工具注册表 + 统一调用入口。

统一入口的意义：权限校验和审计日志只在这里做一次。
任何子智能体想调业务接口，都必须走 registry.invoke()，
物理上避免"某个智能体绕过权限查了数据"。

这是安全治理层「角色权限 + 操作审计」在代码上的强制点。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from ..schemas.common import Capability, PermissionScope
from ..security.audit import audit_logger, digest


@dataclass
class ToolContext:
    """一次工具调用的上下文，由编排层下发。"""

    trace_id: str
    scope: PermissionScope
    elder_id: Optional[str] = None
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolSpec:
    name: str
    description: str
    handler: Callable[..., Any]
    # 可以是单个 Capability，也可以是元组（满足任一即可）。
    # 例：query_health 允许 (HEALTH_READ, HEALTH_HINT_READ)，
    # 家属只拿脱敏提示、护理师拿完整数据，字段级裁剪交给 privacy 层。
    capability: Any = None
    sensitive: bool = False          # 标记为敏感的工具，调用前必须已有工单
    write: bool = False              # 写操作，审计需记录原因

    def required_caps(self) -> tuple:
        if self.capability is None:
            return ()
        if isinstance(self.capability, (tuple, list)):
            return tuple(self.capability)
        return (self.capability,)


class ToolPermissionError(PermissionError):
    """工具级权限不足。编排层捕获后转 human_review 或直接拒绝。"""


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: Dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def get(self, name: str) -> Optional[ToolSpec]:
        return self._tools.get(name)

    def list_names(self) -> List[str]:
        return sorted(self._tools)

    def describe(self) -> List[Dict[str, Any]]:
        """给 LLM 做 function calling 用的工具清单。"""
        return [
            {
                "name": s.name,
                "description": s.description,
                "capability": [c.value for c in s.required_caps()] or None,
                "sensitive": s.sensitive,
            }
            for s in self._tools.values()
        ]

    def invoke(self, name: str, ctx: ToolContext, **kwargs: Any) -> Any:
        spec = self._tools.get(name)
        if spec is None:
            raise KeyError(f"未注册的工具：{name}")

        # 1) 能力校验：满足任一即可；管理员直接放行
        caps = spec.required_caps()
        if caps and not any(ctx.scope.has(c) for c in caps):
            from ..schemas.common import Role
            if ctx.scope.role is not Role.ADMIN:
                needed = " / ".join(c.value for c in caps)
                audit_logger.log(
                    trace_id=ctx.trace_id, actor_id=ctx.scope.actor_id,
                    role=ctx.scope.role, stage="tool_guard", action="denied",
                    tool=name, params=kwargs, elder_id=ctx.elder_id,
                )
                raise ToolPermissionError(
                    f"{ctx.scope.role.value} 无权调用工具 {name}（需要 {needed}）"
                )

        # 2) 敏感工具：必须携带已确认的工单号，防止绕过人工节点
        if spec.sensitive and not ctx.extra.get("review_ticket_id"):
            audit_logger.log(
                trace_id=ctx.trace_id, actor_id=ctx.scope.actor_id,
                role=ctx.scope.role, stage="tool_guard", action="blocked_sensitive",
                tool=name, params=kwargs, elder_id=ctx.elder_id,
                human_intervention=True,
            )
            raise ToolPermissionError(
                f"工具 {name} 属敏感操作，需人工复核工单后才能执行"
            )

        # 3) 调用 + 审计
        result = spec.handler(ctx=ctx, **kwargs)
        audit_logger.log(
            trace_id=ctx.trace_id, actor_id=ctx.scope.actor_id,
            role=ctx.scope.role, stage="tool_call", action="invoke",
            tool=name, params=kwargs, result_digest=digest(result),
            elder_id=ctx.elder_id or kwargs.get("elder_id"),
        )
        return result


tool_registry = ToolRegistry()
