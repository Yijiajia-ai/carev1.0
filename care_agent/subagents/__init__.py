"""四个子智能体：共享同一套档案、权限与业务工具。

    ┌──────────────────────────────┐
    │  护理知识问答  健康数据查询   │
    │  异常预警转人工 日常活动查询  │
    └──────────────┬───────────────┘
                   │ 共享
        ┌──────────┴──────────┐
        │ 老人档案 / 权限 / 工具 │
        └─────────────────────┘
"""

from .alert_handoff import AlertHandoffAgent
from .activity import ActivityAgent
from .base import AgentProfile, AgentRegistry, BaseSubAgent, agent_registry
from .health_query import HealthQueryAgent
from .knowledge_qa import KnowledgeQAAgent

__all__ = [
    "BaseSubAgent", "AgentProfile", "AgentRegistry", "agent_registry",
    "KnowledgeQAAgent", "HealthQueryAgent", "AlertHandoffAgent", "ActivityAgent",
]
