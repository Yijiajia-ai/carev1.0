"""Milvus 入库：只写 Child 的向量与检索字段。

与 PostgreSQL 的分工：
- Milvus：chunk_id / org_id / doc_id / 过滤字段 + dense_vector + sparse_vector + content 副本
- 原文与完整元数据以 PostgreSQL 为准，Milvus 的 content 仅用于检索结果的即时展示

用 upsert 保证幂等：重复入库同一份文档不会产生重复向量。
"""
from __future__ import annotations

from typing import Iterable

from pymilvus import Collection

from app.config.logging import get_logger
from app.milvus.client import get_collection
from app.milvus.schema import CONTENT_LEN

logger = get_logger(__name__)

OUTPUT_FIELDS = [
    "chunk_id", "doc_id", "content", "knowledge_type", "sub_type", "document_name",
    "applicable_role", "permission_level", "region", "effective_status", "version",
    "publish_date", "page", "chunk_index",
]
DENSE_SEARCH_PARAM = {"metric_type": "COSINE", "params": {"ef": 64}}
SPARSE_SEARCH_PARAM = {"metric_type": "IP", "params": {}}


def _safe(value, default=""):
    """Milvus 的 VARCHAR 不接受 None。"""
    return default if value is None else value


def build_row(record: dict, dense: list[float], sparse: dict[int, float]) -> dict:
    """把切分结果 + 向量拼成一行 Milvus 数据。"""
    meta = record.get("metadata") or {}
    content = record["content"]
    if len(content) > CONTENT_LEN - 16:
        content = content[:CONTENT_LEN - 16] + "…"
    return {
        "chunk_id": record["chunk_id"],
        "org_id": _safe(meta.get("org_id")),
        "doc_id": _safe(meta.get("doc_id")),
        "parent_id": _safe(record.get("parent_id")),
        "content": content,
        "knowledge_type": _safe(meta.get("knowledge_type"), "unknown"),
        "sub_type": _safe(meta.get("sub_type")),
        "document_name": _safe(meta.get("document_name")),
        "applicable_role": list(meta.get("applicable_role") or []),
        "permission_level": _safe(meta.get("permission_level"), "staff"),
        "region": _safe(meta.get("region")),
        "effective_status": _safe(meta.get("effective_status"), "valid"),
        "version": _safe(meta.get("version")),
        "publish_date": _safe(meta.get("publish_date")),
        "page": int(record.get("page_no") or 0),
        "chunk_index": int(meta.get("chunk_index") or 0),
        "dense_vector": dense,
        # 稀疏向量不能为空，否则 Milvus 会报错
        "sparse_vector": sparse or {0: 0.0},
    }


def upsert_chunks(rows: list[dict], collection: Collection | None = None) -> int:
    """批量 upsert；返回写入条数。"""
    if not rows:
        return 0
    collection = collection or get_collection()
    # 分批处理，避免单次请求过大
    size = 64
    total = 0
    for start in range(0, len(rows), size):
        batch = rows[start:start + size]
        collection.upsert(batch)
        total += len(batch)
    collection.flush()
    logger.info("Milvus upsert %d 条，集合实体数 %d", total, collection.num_entities)
    return total


def delete_by_doc(doc_id: str, collection: Collection | None = None) -> None:
    """整篇文档下线（版本切换时先删旧版）。"""
    collection = collection or get_collection()
    collection.delete(expr=f'doc_id == "{doc_id}"')
    collection.flush()
    logger.info("Milvus 已删除 doc_id=%s 的向量", doc_id)


def delete_by_chunk_ids(chunk_ids: Iterable[str],
                        collection: Collection | None = None) -> None:
    ids = list(chunk_ids)
    if not ids:
        return
    collection = collection or get_collection()
    quoted = ", ".join(f'"{i}"' for i in ids)
    collection.delete(expr=f"chunk_id in [{quoted}]")
    collection.flush()
