"""工具 2：护理知识检索。

优先走独立 RAG 服务（care_knowledge_agent_v1.0：Milvus + PG + BGE + Rerank），
失败或未启用时降级到主项目内置的内存 BM25 知识库。
返回四要素：答案片段 / 来源文档 / 适用场景 / 是否需要人工确认。
"""

from __future__ import annotations

from typing import List, Optional

import requests

from ..config import settings
from ..knowledge import knowledge_base
from ..schemas.common import Capability, Source
from ..schemas.knowledge import KnowledgeChunk, KnowledgeQuery, KnowledgeResponse
from .base import ToolContext, ToolSpec, tool_registry


def _search_rag(kq: KnowledgeQuery, role: str = "") -> Optional[KnowledgeResponse]:
    """调用独立 RAG 服务的 /qa/search，失败返回 None 由调用方降级。"""
    cfg = settings.rag
    if not cfg.enabled:
        return None
    try:
        payload = {
            "query": kq.query,
            "top_k": kq.top_k,
            "include_parent": True,
            "use_rerank": True,
        }
        if role:
            payload["roles"] = [role]
        resp = requests.post(
            cfg.api_base.rstrip("/") + "/qa/search",
            json=payload,
            timeout=cfg.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        sources = data.get("sources") or []
        if not sources:
            return KnowledgeResponse(message="RAG 检索未命中，建议转人工确认")

        chunks = []
        for item in sources:
            content = item.get("content") or item.get("parent_content") or ""
            source = Source(
                doc_id=str(item.get("doc_id") or item.get("chunk_id") or ""),
                title=str(item.get("document_name") or item.get("doc_id") or "知识库文档"),
                doc_type=str(item.get("knowledge_type") or "护理知识"),
                snippet=content[:400],
                score=float(item.get("score") or 0),
                page=item.get("page"),
                data_system="RAG知识库",
            )
            chunks.append(KnowledgeChunk(
                text=content,
                source=source,
                applicable_scene=str(item.get("knowledge_type") or ""),
                need_human=False,
            ))
        return KnowledgeResponse(
            chunks=chunks,
            need_human=False,
            message=f"RAG 命中 {len(chunks)} 个片段（rerank={data.get('use_rerank')}）",
        )
    except Exception:
        return None


def _search_local(kq: KnowledgeQuery) -> KnowledgeResponse:
    hits = knowledge_base.retrieve(kq.query, top_k=kq.top_k, filters=kq.filters)
    if not hits:
        return KnowledgeResponse(message="知识库未命中，建议转人工确认")
    chunks = [
        KnowledgeChunk(
            text=chunk.text,
            source=chunk.to_source(score),
            applicable_scene=chunk.applicable_scene,
            need_human=chunk.need_human,
        )
        for chunk, score in hits
    ]
    return KnowledgeResponse(
        chunks=chunks,
        need_human=any(c.need_human for c in chunks),
        message=f"命中 {len(chunks)} 个片段（本地知识库）",
    )


def search_knowledge(ctx: ToolContext, query: str,
                     top_k: Optional[int] = None,
                     filters: Optional[List[str]] = None,
                     elder_id: Optional[str] = None,
                     **_: object) -> KnowledgeResponse:
    kq = KnowledgeQuery(
        query=query,
        top_k=top_k or settings.vector.top_k,
        filters=filters or [],
        elder_id=elder_id,
    )
    role = getattr(getattr(ctx, "scope", None), "role", None)
    role_value = getattr(role, "value", str(role)) if role else ""
    result = _search_rag(kq, role_value)
    if result is not None:
        return result
    return _search_local(kq)


def register() -> None:
    tool_registry.register(ToolSpec(
        name="search_knowledge",
        description="检索护理知识库（RAG：Milvus+PG+BGE+Rerank；降级为本地BM25），"
                    "返回答案片段、来源文档、适用场景、是否需人工确认。",
        handler=search_knowledge,
        capability=Capability.KNOWLEDGE_READ,
    ))
