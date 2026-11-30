"""子智能体 1：护理知识问答。

PDF 能力：回答护理流程、应急处置、照护要点。
PDF 工具：知识库检索、SOP 查询、转人工。

边界：只回答"制度/SOP 怎么规定"，不回答"这位老人该怎么治"。
后者属医疗判断，转人工。
"""

from __future__ import annotations

from typing import Any, Dict

from ..orchestration.nodes import knowledge_retriever
from ..schemas.common import Intent
from .base import AgentProfile, BaseSubAgent, agent_registry

PROFILE = AgentProfile(
    key="knowledge_qa",
    display_name="护理知识问答智能体",
    intents=[Intent.KNOWLEDGE_QA],
    tool_names=["search_knowledge", "get_elder_profile"],
    entry_node="knowledge_retriever",
    description="回答护理流程、应急处置、照护要点类问题，答案带来源文档与适用场景。",
    system_prompt=(
        "你是养老机构的护理知识助手。只依据检索到的 SOP、应急预案、培训材料、"
        "机构制度回答，不臆测、不补充文档里没有的操作步骤。\n"
        "回答结构：先给结论（该怎么做），再给依据（文档名），最后说明适用场景与注意事项。\n"
        "若检索结果为空或存在冲突，明确说明并建议联系护理主管。\n"
        "禁止输出药物剂量调整、诊断结论。"
    ),
    guardrails=[
        "不回答超出知识库范围的护理操作",
        "涉及用药/诊断一律转人工",
        "答案必须附来源文档名",
    ],
)


class KnowledgeQAAgent(BaseSubAgent):
    profile = PROFILE

    def run(self, state: Dict[str, Any]) -> Dict[str, Any]:
        return knowledge_retriever.run(state)


agent_registry.register(KnowledgeQAAgent())
