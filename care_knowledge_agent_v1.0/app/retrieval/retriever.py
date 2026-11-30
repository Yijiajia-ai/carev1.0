"""知识检索：Milvus 混合检索（Dense + Sparse / RRF）-> BGE-Reranker 精排 -> 回 PostgreSQL 补 Parent 上下文。

流程：
    用户问题 -> BGE-M3（dense + sparse）
             -> Milvus 双路召回（org_id / knowledge_type / 时效 / 权限过滤）
             -> RRF 融合排序（快，负责召回全）
             -> BGE-Reranker 对 top-N 候选精排（慢，负责排得准）
             -> 按 parent_id 回 PostgreSQL 取 Parent 原文，作为生成阶段的完整上下文

Child 负责检索精度，Parent 负责上下文完整度，两者通过 parent_id 关联。
精排可以整体关闭（RETRIEVAL_USE_RERANKER=False 或 search(use_rerank=False)），
关闭后直接返回 RRF 顺序，链路不会中断。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Sequence

from app.config.logging import get_logger
from app.config.settings import get_settings
from app.database.postgres import session_scope
from app.database.repository import get_parents
from app.milvus.client import get_collection
from app.milvus.ingest import DENSE_SEARCH_PARAM, OUTPUT_FIELDS, SPARSE_SEARCH_PARAM
from app.retrieval.embedding import BGEM3Embedder, get_embedder
from app.retrieval.reranker import BGEReranker, get_reranker

logger = get_logger(__name__)


@dataclass
class RetrievedChunk:
    """一条检索结果：Child 原文 + 可选 Parent 上下文。

    score 是最终排序依据：启用精排时为 rerank_score，否则为 rrf_score。
    """

    chunk_id: str
    parent_id: str | None
    content: str
    score: float
    rrf_score: float = 0.0
    metadata: dict = field(default_factory=dict)
    dense_rank: int | None = None
    sparse_rank: int | None = None
    rerank_score: float | None = None
    rerank_rank: int | None = None
    parent_content: str | None = None


def _escape(value: str) -> str:
    return str(value).replace('"', '\\"')


def build_filter(org_id: str, knowledge_types: Sequence[str] | None = None,
                 permission_levels: Sequence[str] | None = None,
                 doc_ids: Sequence[str] | None = None,
                 effective_only: bool = True) -> str:
    """生成 Milvus 过滤表达式；机构过滤是硬条件，任何时候都不能省。"""
    parts = [f'org_id == "{_escape(org_id)}"']
    if effective_only:
        parts.append('effective_status == "valid"')
    if knowledge_types:
        values = ", ".join(f'"{_escape(t)}"' for t in knowledge_types)
        parts.append(f"knowledge_type in [{values}]")
    if permission_levels:
        values = ", ".join(f'"{_escape(p)}"' for p in permission_levels)
        parts.append(f"permission_level in [{values}]")
    if doc_ids:
        values = ", ".join(f'"{_escape(d)}"' for d in doc_ids)
        parts.append(f"doc_id in [{values}]")
    return " and ".join(parts)


def rrf_fusion(rank_lists: Sequence[Sequence[str]], k: int = 60) -> dict[str, float]:
    """Reciprocal Rank Fusion：多路召回融合，不依赖各路分数的量纲。"""
    scores: dict[str, float] = {}
    for ranks in rank_lists:
        for rank, chunk_id in enumerate(ranks, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (k + rank)
    return scores


class KnowledgeRetriever:
    """混合检索器。"""

    def __init__(self, embedder: BGEM3Embedder | None = None, collection=None,
                 reranker: BGEReranker | None = None):
        self.embedder = embedder or get_embedder()
        self._collection = collection
        self._reranker = reranker

    @property
    def collection(self):
        if self._collection is None:
            self._collection = get_collection()
        return self._collection

    @property
    def reranker(self) -> BGEReranker | None:
        """精排器按需构造；权重缺失时返回 None，检索自动退回 RRF 顺序。"""
        if self._reranker is None:
            try:
                self._reranker = get_reranker()
            except Exception as exc:  # noqa: BLE001 模型不可用不应拖垮检索
                logger.warning("Reranker 不可用，跳过精排：%s", exc)
                return None
        return self._reranker

    def search(self, query: str, org_id: str | None = None, top_k: int | None = None,
               knowledge_types: Sequence[str] | None = None,
               permission_levels: Sequence[str] | None = None,
               roles: Sequence[str] | None = None,
               doc_ids: Sequence[str] | None = None,
               include_parent: bool | None = None,
               use_rerank: bool | None = None) -> list[RetrievedChunk]:
        settings = get_settings()
        top_k = top_k or settings.RETRIEVAL_TOP_K
        candidates = max(settings.RETRIEVAL_CANDIDATES, top_k)
        org_id = org_id or settings.DEFAULT_ORG_ID
        if include_parent is None:
            include_parent = settings.RETRIEVAL_INCLUDE_PARENT
        if use_rerank is None:
            use_rerank = settings.RETRIEVAL_USE_RERANKER
        # 精排只对 RRF 后的少量候选打分，所以召回池要留够
        pool_size = max(settings.RETRIEVAL_RERANK_CANDIDATES, top_k) if use_rerank else top_k

        dense, sparse = self.embedder.encode_query(query)
        expr = build_filter(org_id, knowledge_types, permission_levels, doc_ids)

        dense_hits = self.collection.search(
            data=[dense], anns_field="dense_vector",
            param=DENSE_SEARCH_PARAM, limit=candidates, expr=expr,
            output_fields=OUTPUT_FIELDS + ["parent_id"],
        )[0]
        sparse_hits = self.collection.search(
            data=[sparse or {0: 0.0}], anns_field="sparse_vector",
            param=SPARSE_SEARCH_PARAM, limit=candidates, expr=expr,
            output_fields=OUTPUT_FIELDS + ["parent_id"],
        )[0]

        dense_ranks = [h.entity.get("chunk_id") for h in dense_hits]
        sparse_ranks = [h.entity.get("chunk_id") for h in sparse_hits]
        scores = rrf_fusion([dense_ranks, sparse_ranks], k=settings.RETRIEVAL_RRF_K)

        infos: dict[str, dict] = {}
        dense_rank_map = {cid: i + 1 for i, cid in enumerate(dense_ranks)}
        sparse_rank_map = {cid: i + 1 for i, cid in enumerate(sparse_ranks)}
        for hit in list(dense_hits) + list(sparse_hits):
            cid = hit.entity.get("chunk_id")
            if cid not in infos:
                infos[cid] = {f: hit.entity.get(f) for f in OUTPUT_FIELDS + ["parent_id"]}

        pool: list[RetrievedChunk] = []
        for chunk_id, score in sorted(scores.items(), key=lambda kv: kv[1], reverse=True):
            info = infos.get(chunk_id)
            if not info:
                continue
            if roles and not self._match_role(info.get("applicable_role"), roles):
                continue
            pool.append(RetrievedChunk(
                chunk_id=chunk_id,
                parent_id=info.get("parent_id"),
                content=info.get("content", ""),
                score=round(score, 6),
                rrf_score=round(score, 6),
                metadata=self._metadata_of(info),
                dense_rank=dense_rank_map.get(chunk_id),
                sparse_rank=sparse_rank_map.get(chunk_id),
            ))
            if len(pool) >= pool_size:
                break

        results = self._rerank(query, pool, top_k) if use_rerank else pool[:top_k]

        if include_parent and results:
            self._attach_parents(results)
        return results

    def _rerank(self, query: str, pool: list[RetrievedChunk],
                top_k: int) -> list[RetrievedChunk]:
        """对 RRF 候选做精排；任何异常都退回 RRF 顺序，保证链路可用。"""
        settings = get_settings()
        reranker = self.reranker
        if not reranker or len(pool) <= 1:
            return pool[:top_k]

        scored: list[tuple[int, float]] = []
        try:
            scored = reranker.rerank(query, [c.content for c in pool])
        except Exception as exc:  # noqa: BLE001
            logger.warning("精排失败，退回 RRF 顺序：%s", exc)
            return pool[:top_k]

        results: list[RetrievedChunk] = []
        for rank, (index, score) in enumerate(scored, start=1):
            if score < settings.RETRIEVAL_RERANK_MIN_SCORE:
                continue
            chunk = pool[index]
            chunk.rerank_score = score
            chunk.rerank_rank = rank
            chunk.score = score
            results.append(chunk)
            if len(results) >= top_k:
                break
        return results

    @staticmethod
    def _match_role(chunk_roles: Iterable[str] | None, wanted: Sequence[str]) -> bool:
        """角色过滤放在检索后做：Milvus 的数组过滤写法受版本影响，Python 侧更稳。"""
        chunk_roles = list(chunk_roles or [])
        if not chunk_roles:  # 未限定角色视为对所有人生效
            return True
        return bool(set(chunk_roles) & set(wanted))

    @staticmethod
    def _metadata_of(info: dict) -> dict:
        return {
            "doc_id": info.get("doc_id"),
            "document_name": info.get("document_name"),
            "knowledge_type": info.get("knowledge_type"),
            "sub_type": info.get("sub_type"),
            "permission_level": info.get("permission_level"),
            "region": info.get("region"),
            "effective_status": info.get("effective_status"),
            "version": info.get("version"),
            "publish_date": info.get("publish_date"),
            "page": info.get("page"),
            "chunk_index": info.get("chunk_index"),
            "applicable_role": info.get("applicable_role"),
        }

    @staticmethod
    def _attach_parents(results: list[RetrievedChunk]) -> None:
        """按 parent_id 回 PostgreSQL 取 Parent 原文，补全上下文。"""
        parent_ids = [r.parent_id for r in results if r.parent_id]
        if not parent_ids:
            return
        with session_scope() as session:
            parents = get_parents(session, parent_ids)
        for result in results:
            parent = parents.get(result.parent_id or "")
            if parent:
                result.parent_content = parent["content"]
