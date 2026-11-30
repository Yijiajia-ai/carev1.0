"""接口出入参模型。

约定：
- org_id 由服务端（配置/认证上下文）兜底，客户端可传但必须属于本机构，
  正式接入认证后应改为从 token 解析，不接受前端任意传。
- 所有检索参数都可省略，缺省值取自配置（见 app/config/settings.py）。
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    """检索请求：只召回，不生成。"""

    query: str = Field(..., min_length=1, max_length=1000, description="用户问题")
    org_id: str | None = Field(None, description="机构 ID，缺省取配置 DEFAULT_ORG_ID")
    top_k: int | None = Field(None, ge=1, le=50, description="返回条数")
    knowledge_types: list[str] | None = Field(None, description="知识分类过滤，如 nursing / policy")
    roles: list[str] | None = Field(None, description="适用角色过滤，如 caregiver / nurse")
    doc_ids: list[str] | None = Field(None, description="限定文档")
    permission_levels: list[str] | None = Field(None, description="权限等级过滤")
    use_rerank: bool | None = Field(None, description="是否启用 BGE-Reranker 精排")
    include_parent: bool | None = Field(None, description="是否回 PostgreSQL 取 Parent 上下文")


class ChatTurn(BaseModel):
    """多轮对话中的一轮（可选）。"""

    role: str = Field(..., pattern="^(user|assistant)$")
    content: str = Field(..., min_length=1, max_length=4000)


class AskRequest(SearchRequest):
    """问答请求：检索 + 生成。"""

    history: list[ChatTurn] | None = Field(None, description="历史对话，最多取最近 6 轮")
    use_llm: bool | None = Field(None, description="是否调用大模型生成；缺省按是否配置了 LLM 决定")
    with_context: bool = Field(True, description="是否回传拼好的上下文，便于上层自行接模型")


class SourceItem(BaseModel):
    """一条命中结果：Child 原文 + 溯源信息 + 可选 Parent 上下文。"""

    index: int = Field(..., description="引用编号，与答案中的 [1][2] 对应")
    chunk_id: str
    parent_id: str | None = None
    doc_id: str | None = None
    document_name: str | None = None
    knowledge_type: str | None = None
    page: int | None = None
    score: float = Field(..., description="最终排序分（精排分为精排结果，否则为 RRF 分）")
    rrf_score: float
    dense_rank: int | None = None
    sparse_rank: int | None = None
    rerank_score: float | None = None
    content: str = Field(..., description="Child 原文，答案的依据")
    parent_content: str | None = Field(None, description="Parent 上下文，生成时作为补充")


class SearchResponse(BaseModel):
    query: str
    org_id: str
    took_ms: int
    use_rerank: bool
    count: int
    sources: list[SourceItem]


class AskResponse(SearchResponse):
    answer: str | None = Field(None, description="生成的答案；未配置 LLM 时为 None")
    mode: str = Field(..., description="rag=检索+生成；retrieval_only=只检索；llm_failed=生成失败但检索成功")
    llm_model: str | None = None
    llm_error: str | None = None
    context: str | None = Field(None, description="拼装好的上下文，可直接喂给任意大模型")


class HealthResponse(BaseModel):
    status: str = Field(..., description="ok / degraded / error")
    postgres: str
    milvus: str
    embedding_model: str
    reranker_model: str
    llm: str
    details: dict = Field(default_factory=dict)
