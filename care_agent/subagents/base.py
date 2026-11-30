"""子智能体基类。

分层定位
--------
- **子智能体**回答"我能处理什么意图、我有哪些工具、我的行为边界是什么"；
- **节点**回答"具体怎么执行"（取数、校验、组装）。

一个子智能体 = 角色设定（system prompt）+ 意图归属 + 工具白名单 + 执行入口。
这样四个智能体共享同一套老人档案、权限体系和业务工具，
不会各自造一套查询逻辑 —— 这是 PDF 反复强调的"不要各自孤立"。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from ..schemas.common import Intent
from ..tools.base import ToolSpec


@dataclass
class AgentProfile:
    key: str
    display_name: str
    intents: List[Intent]
    tool_names: List[str]
    system_prompt: str
    # 允许调用的节点（编排层据此路由）
    entry_node: str
    description: str = ""
    # 该智能体自己的硬边界，写进 prompt，也用于代码审查
    guardrails: List[str] = field(default_factory=list)


class BaseSubAgent(ABC):
    profile: AgentProfile

    def handles(self, intent: Intent) -> bool:
        return intent in self.profile.intents

    def tools(self, registry: Any) -> List[ToolSpec]:
        """返回该智能体被授权的工具集合（白名单，不是全量）。"""
        specs: List[ToolSpec] = []
        for name in self.profile.tool_names:
            spec = registry.get(name)
            if spec:
                specs.append(spec)
        return specs

    def function_schemas(self, registry: Any) -> List[Dict[str, Any]]:
        """给 LLM function calling 用的工具描述 —— 只暴露白名单内的工具。"""
        return [
            {"name": s.name, "description": s.description,
             "sensitive": s.sensitive}
            for s in self.tools(registry)
        ]

    @abstractmethod
    def run(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """执行该智能体负责的节点，返回局部状态更新。"""
        raise NotImplementedError

    def answer_style(self) -> str:
        """回答风格约束，注入 LLM 提示词。"""
        return ("结论必须可溯源：引用知识要给文档名，引用数据要给时间；"
                "不做医学诊断，不替护理师做处置决定。")


class AgentRegistry:
    def __init__(self) -> None:
        self._agents: Dict[str, BaseSubAgent] = {}

    def register(self, agent: BaseSubAgent) -> None:
        self._agents[agent.profile.key] = agent

    def get(self, key: str) -> Optional[BaseSubAgent]:
        return self._agents.get(key)

    def all(self) -> List[BaseSubAgent]:
        return list(self._agents.values())

    def for_intent(self, intent: Intent) -> List[BaseSubAgent]:
        return [a for a in self._agents.values() if a.handles(intent)]

    def describe(self) -> List[Dict[str, Any]]:
        return [
            {"key": a.profile.key, "name": a.profile.display_name,
             "intents": [i.value for i in a.profile.intents],
             "tools": a.profile.tool_names,
             "entry_node": a.profile.entry_node}
            for a in self._agents.values()
        ]


agent_registry = AgentRegistry()
