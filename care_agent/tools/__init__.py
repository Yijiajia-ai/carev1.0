"""工具层：注册所有业务接口适配器。

import 本包即完成注册，编排层无需关心有哪些工具。
新增工具只需写一个 register() 并在下面加一行。
"""

from .base import (
    ToolContext,
    ToolPermissionError,
    ToolRegistry,
    ToolSpec,
    tool_registry,
)
from . import activity_api, alert_api, elder_api, health_api, knowledge_api, notify
from .rule_engine import RuleEngine


def bootstrap_tools() -> ToolRegistry:
    """幂等注册：重复调用不会重复登记（dict 覆盖写）。"""
    for mod in (elder_api, knowledge_api, health_api, alert_api, activity_api, notify):
        mod.register()
    return tool_registry


# 导入即注册，简化调用方
bootstrap_tools()

__all__ = [
    "ToolContext", "ToolPermissionError", "ToolRegistry", "ToolSpec",
    "tool_registry", "bootstrap_tools", "RuleEngine",
]
