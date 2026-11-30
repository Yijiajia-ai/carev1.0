"""知识问答接口：检索（/qa/search）与问答（/qa/ask）。

问答 = Dense + Sparse 召回 -> RRF -> Reranker 精排 -> 回 PG 取 Parent -> 拼上下文 -> LLM 生成。
未配置 LLM 时只返回检索结果与拼好的上下文（mode=retrieval_only），
上层 Agent / 前端可以拿 context 自己去调模型。
"""
from __future__ import annotations

import time

from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from app.api import schemas
from app.api.deps import get_retriever
from app.config.logging import get_logger
from app.config.settings import get_settings
from app.llm.client import LLMError, get_chat_client, llm_enabled

logger = get_logger(__name__)
router = APIRouter(prefix="/qa", tags=["知识问答"])

SYSTEM_PROMPT = (
    "你是养老机构的知识助手，只能依据【参考资料】回答用户问题。\n"
    "规则：\n"
    "1. 每个结论都要标注引用，格式为 [1] 或 [1][2]，编号对应参考资料序号。\n"
    "2. 参考资料没有的内容，直接回答“资料中未提及，无法确认”，不要编造。\n"
    "3. 涉及操作规范、应急处置、制度条款时，按资料原文表述回答，不要自行发挥。\n"
    "4. 用中文回答，简洁、可执行。"
)

CONTEXT_TEMPLATE = "【参考资料】\n{body}\n\n【用户问题】\n{query}"
MAX_HISTORY_TURNS = 6


def _to_sources(hits) -> list[schemas.SourceItem]:
    return [
        schemas.SourceItem(
            index=i,
            chunk_id=hit.chunk_id,
            parent_id=hit.parent_id,
            doc_id=hit.metadata.get("doc_id"),
            document_name=hit.metadata.get("document_name"),
            knowledge_type=hit.metadata.get("knowledge_type"),
            page=hit.metadata.get("page"),
            score=hit.score,
            rrf_score=hit.rrf_score,
            dense_rank=hit.dense_rank,
            sparse_rank=hit.sparse_rank,
            rerank_score=hit.rerank_score,
            content=hit.content,
            parent_content=hit.parent_content,
        )
        for i, hit in enumerate(hits, start=1)
    ]


def build_context(sources: list[schemas.SourceItem]) -> str:
    """把命中结果拼成可直接喂给大模型的上下文，带 [n] 编号便于引用。"""
    blocks = []
    for source in sources:
        location = source.document_name or source.doc_id or source.chunk_id
        page = f"，第{source.page}页" if source.page else ""
        blocks.append(f"[{source.index}] 来源：{location}{page}\n{source.content}")
    return "\n\n".join(blocks)


def build_messages(query: str, context: str,
                   history: list[schemas.ChatTurn] | None) -> list[dict]:
    messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    for turn in (history or [])[-MAX_HISTORY_TURNS:]:
        messages.append({"role": turn.role, "content": turn.content})
    messages.append({"role": "user", "content": CONTEXT_TEMPLATE.format(body=context, query=query)})
    return messages


async def _retrieve(request: schemas.SearchRequest) -> tuple[list, bool, str, int]:
    settings = get_settings()
    started = time.perf_counter()
    retriever = get_retriever()
    hits = await run_in_threadpool(
        retriever.search,
        request.query,
        org_id=request.org_id,
        top_k=request.top_k,
        knowledge_types=request.knowledge_types,
        permission_levels=request.permission_levels,
        roles=request.roles,
        doc_ids=request.doc_ids,
        include_parent=request.include_parent if request.include_parent is not None else True,
        use_rerank=request.use_rerank if request.use_rerank is not None
        else settings.RETRIEVAL_USE_RERANKER,
    )
    took_ms = int((time.perf_counter() - started) * 1000)
    use_rerank = request.use_rerank if request.use_rerank is not None else settings.RETRIEVAL_USE_RERANKER
    logger.info("检索 query=%r org=%s hits=%d took=%dms rerank=%s",
                request.query[:60], request.org_id or settings.DEFAULT_ORG_ID,
                len(hits), took_ms, use_rerank)
    return hits, use_rerank, request.org_id or settings.DEFAULT_ORG_ID, took_ms


@router.post("/search", response_model=schemas.SearchResponse, summary="知识检索（不生成答案）")
async def search(request: schemas.SearchRequest) -> schemas.SearchResponse:
    """只做检索：用于调试召回效果，或给上层 Agent 自行组织 Prompt。"""
    hits, use_rerank, org_id, took_ms = await _retrieve(request)
    sources = _to_sources(hits)
    return schemas.SearchResponse(
        query=request.query,
        org_id=org_id,
        took_ms=took_ms,
        use_rerank=use_rerank,
        count=len(sources),
        sources=sources,
    )


@router.post("/ask", response_model=schemas.AskResponse, summary="知识问答（检索 + 生成）")
async def ask(request: schemas.AskRequest) -> schemas.AskResponse:
    settings = get_settings()
    started = time.perf_counter()
    hits, use_rerank, org_id, _ = await _retrieve(request)
    sources = _to_sources(hits)
    context = build_context(sources)

    use_llm = request.use_llm if request.use_llm is not None else llm_enabled(settings)
    client = get_chat_client() if use_llm else None
    answer: str | None = None
    mode = "retrieval_only"
    llm_error: str | None = None

    if use_llm and client is None:
        mode = "retrieval_only"
        llm_error = "未配置 LLM_BASE_URL，只返回检索结果"
    elif use_llm and client is not None:
        if not sources:
            answer = "资料中未检索到相关内容，无法回答。"
            mode = "rag"
        else:
            try:
                answer = await client.achat(build_messages(request.query, context, request.history))
                mode = "rag"
            except LLMError as exc:
                logger.warning("大模型调用失败，降级为只检索：%s", exc)
                mode = "llm_failed"
                llm_error = str(exc)

    return schemas.AskResponse(
        query=request.query,
        org_id=org_id,
        took_ms=int((time.perf_counter() - started) * 1000),
        use_rerank=use_rerank,
        count=len(sources),
        sources=sources,
        answer=answer,
        mode=mode,
        llm_model=client.model if client else None,
        llm_error=llm_error,
        context=context if request.with_context else None,
    )
