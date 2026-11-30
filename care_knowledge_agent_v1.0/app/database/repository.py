"""知识库 PostgreSQL 读写。

职责划分：
- PostgreSQL：文档主表 + Parent/Child 原文 + 完整元数据（溯源、权限过滤、重建向量）
- Milvus：只存 Child 向量与检索所需字段副本（见 app/milvus/ingest.py）

入库顺序固定为「先写 PG（pending）-> 再写 Milvus -> 成功后置 synced」，
任何一步失败都能从 PG 的 vector_status 看出来，不会出现"PG 有、Milvus 没有"的隐性不一致。
"""
from __future__ import annotations

from datetime import date
from typing import Iterable

from sqlalchemy import select

from app.config.logging import get_logger
from app.database.models import KnowledgeChunk, KnowledgeDocument

logger = get_logger(__name__)

# 需要向量化的只有 Child；Parent 仅存原文
VECTOR_STATUS_SYNCED = "synced"
VECTOR_STATUS_PENDING = "pending"
VECTOR_STATUS_FAILED = "failed"
VECTOR_STATUS_NA = "na"  # Parent，无需向量


def _to_date(value) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def upsert_document(session, doc_meta: dict, status: str = "processing") -> KnowledgeDocument:
    """按 doc_id 幂等写入文档主表。"""
    doc = session.scalar(
        select(KnowledgeDocument).where(KnowledgeDocument.doc_id == doc_meta["doc_id"]))
    if doc is None:
        doc = KnowledgeDocument(doc_id=doc_meta["doc_id"])
        session.add(doc)

    doc.org_id = doc_meta.get("org_id", "org_001")
    doc.document_name = doc_meta.get("document_name", doc_meta["doc_id"])
    doc.file_path = doc_meta.get("source_file") or doc_meta.get("file_path") or ""
    doc.file_type = doc_meta.get("file_type") or "pdf"
    doc.knowledge_type = doc_meta.get("knowledge_type", "")
    doc.sub_type = doc_meta.get("sub_type")
    doc.applicable_role = doc_meta.get("applicable_role") or []
    doc.permission_level = doc_meta.get("permission_level", "staff")
    doc.region = doc_meta.get("region")
    doc.publish_date = _to_date(doc_meta.get("publish_date"))
    doc.version = doc_meta.get("version")
    doc.effective_status = doc_meta.get("effective_status", "valid")
    doc.status = status
    return doc


def upsert_chunks(session, chunks: Iterable[dict]) -> int:
    """按 chunk_id 幂等写入 Chunk；已存在则更新内容与元数据。"""
    written = 0
    for record in chunks:
        meta = dict(record.get("metadata") or {})
        chunk = session.scalar(
            select(KnowledgeChunk).where(KnowledgeChunk.chunk_id == record["chunk_id"]))
        if chunk is None:
            chunk = KnowledgeChunk(chunk_id=record["chunk_id"])
            session.add(chunk)
        chunk.org_id = meta.get("org_id") or "org_001"
        chunk.doc_id = meta.get("doc_id", "")
        chunk.chunk_index = int(record.get("metadata", {}).get("chunk_index", 0))
        chunk.content = record["content"]
        chunk.metadata_ = meta
        chunk.token_count = record.get("char_count")  # 中文按字符数估算
        # 新写入或内容变更时重置为 pending，等待向量同步
        chunk.vector_status = (
            VECTOR_STATUS_NA if meta.get("chunk_level") == "parent" else VECTOR_STATUS_PENDING
        )
        written += 1
    session.flush()
    return written


def set_vector_status(session, chunk_ids: Iterable[str], status: str) -> int:
    ids = list(chunk_ids)
    if not ids:
        return 0
    changed = 0
    for chunk_id in ids:
        chunk = session.scalar(
            select(KnowledgeChunk).where(KnowledgeChunk.chunk_id == chunk_id))
        if chunk is not None:
            chunk.vector_status = status
            changed += 1
    session.flush()
    return changed


def finish_document(session, doc_id: str, chunk_count: int,
                    status: str = "completed", error: str | None = None) -> None:
    doc = session.scalar(
        select(KnowledgeDocument).where(KnowledgeDocument.doc_id == doc_id))
    if doc is not None:
        doc.chunk_count = chunk_count
        doc.status = status
        doc.error_message = error


def get_parents(session, parent_ids: Iterable[str]) -> dict[str, dict]:
    """按 parent_id 批量取回 Parent 原文，用于给检索结果补上下文。"""
    ids = [p for p in parent_ids if p]
    if not ids:
        return {}
    rows = session.scalars(
        select(KnowledgeChunk).where(KnowledgeChunk.chunk_id.in_(ids))).all()
    return {
        row.chunk_id: {
            "chunk_id": row.chunk_id,
            "content": row.content,
            "metadata": row.metadata_ or {},
        }
        for row in rows
    }


def get_chunk(session, chunk_id: str) -> dict | None:
    row = session.scalar(
        select(KnowledgeChunk).where(KnowledgeChunk.chunk_id == chunk_id))
    if row is None:
        return None
    return {"chunk_id": row.chunk_id, "content": row.content, "metadata": row.metadata_ or {}}


def delete_document(session, doc_id: str) -> int:
    """删除文档及其全部 Chunk（Milvus 侧需另行删除）。"""
    chunks = session.scalars(
        select(KnowledgeChunk).where(KnowledgeChunk.doc_id == doc_id)).all()
    count = len(chunks)
    for chunk in chunks:
        session.delete(chunk)
    doc = session.scalar(
        select(KnowledgeDocument).where(KnowledgeDocument.doc_id == doc_id))
    if doc is not None:
        session.delete(doc)
    session.flush()
    return count
