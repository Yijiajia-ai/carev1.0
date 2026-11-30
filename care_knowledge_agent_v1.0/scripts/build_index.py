"""把切分结果入库：PostgreSQL 存 Parent/Child 原文，Milvus 存 Child 向量。

顺序固定为「先 PG（pending）-> 再 Milvus -> 成功后置 synced」，
任何一步失败都能从 knowledge_chunks.vector_status 看出来，不会出现半入库状态。

用法：
    python scripts/build_index.py                      # 全量入库
    python scripts/build_index.py --category policy    # 只入政策
    python scripts/build_index.py --limit 2            # 每个分类先入 2 份试跑
    python scripts/build_index.py --dry-run            # 只写 PostgreSQL，不做向量化
    python scripts/build_index.py --recreate           # 重建 Milvus 集合（清空向量）
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config.logging import get_logger, setup_logging  # noqa: E402
from app.config.settings import BASE_DIR, get_settings  # noqa: E402
from app.database.postgres import session_scope  # noqa: E402
from app.database.repository import (  # noqa: E402
    VECTOR_STATUS_FAILED,
    VECTOR_STATUS_SYNCED,
    finish_document,
    set_vector_status,
    upsert_chunks as pg_upsert_chunks,
    upsert_document,
)
from app.milvus.index import create_indexes, load_collection  # noqa: E402
from app.milvus.ingest import build_row, upsert_chunks as milvus_upsert_chunks  # noqa: E402
from app.milvus.schema import create_collection  # noqa: E402
from app.retrieval.embedding import BGEM3Embedder  # noqa: E402

logger = get_logger(__name__)


def load_payloads(chunks_dir: Path) -> list[dict]:
    return [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(chunks_dir.rglob("*.chunks.json"))]


def ensure_collection(recreate: bool):
    from app.milvus.client import connect

    connect()
    collection = create_collection(drop_if_exists=recreate)
    create_indexes(collection)
    load_collection(collection)
    return collection


def write_pg(payload: dict) -> int:
    """写入文档主表与全部 Chunk（Parent + Child）。"""
    doc_meta = payload["doc_meta"]
    with session_scope() as session:
        doc = upsert_document(session, doc_meta, status="processing")
        count = pg_upsert_chunks(session, payload["parents"] + payload["children"])
        doc.chunk_count = count
    return count


def index_one(payload: dict, embedder: BGEM3Embedder, collection) -> int:
    """向量化 Child 并写入 Milvus。"""
    children = payload["children"]
    if not children:
        return 0
    result = embedder.encode_documents([c["content"] for c in children])
    rows = [build_row(child, dense, sparse)
            for child, dense, sparse in zip(children, result.dense, result.sparse)]
    milvus_upsert_chunks(rows, collection=collection)
    with session_scope() as session:
        set_vector_status(session, [c["chunk_id"] for c in children], VECTOR_STATUS_SYNCED)
    return len(rows)


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="切分结果入库（PG + Milvus）")
    parser.add_argument("--category", help="只入指定分类")
    parser.add_argument("--doc-id", help="只入指定 doc_id")
    parser.add_argument("--limit", type=int, default=0, help="每个分类最多入几份")
    parser.add_argument("--dry-run", action="store_true", help="只写 PostgreSQL，跳过向量化")
    parser.add_argument("--recreate", action="store_true", help="重建 Milvus 集合")
    parser.add_argument("--chunks-dir", help="切分结果目录，默认 data/chunks")
    args = parser.parse_args()

    settings = get_settings()
    chunks_dir = Path(args.chunks_dir) if args.chunks_dir else BASE_DIR / settings.CHUNK_DIR
    if not chunks_dir.exists():
        logger.error("切分结果不存在，请先运行：python scripts/split_documents.py")
        return

    payloads = load_payloads(chunks_dir)
    if args.category:
        payloads = [p for p in payloads
                    if p["doc_meta"].get("knowledge_type") == args.category]
    if args.doc_id:
        payloads = [p for p in payloads if p["doc_meta"].get("doc_id") == args.doc_id]
    if args.limit:
        picked, seen = [], {}
        for payload in payloads:
            key = payload["doc_meta"].get("knowledge_type", "misc")
            seen[key] = seen.get(key, 0) + 1
            if seen[key] <= args.limit:
                picked.append(payload)
        payloads = picked

    logger.info("待入库 %d 份文档（dry_run=%s）", len(payloads), args.dry_run)
    collection = None if args.dry_run else ensure_collection(args.recreate)
    embedder = None if args.dry_run else BGEM3Embedder()

    total_chunks, total_vectors, failed = 0, 0, 0
    for payload in payloads:
        doc_id = payload["doc_meta"].get("doc_id")
        name = payload["doc_meta"].get("document_name")
        try:
            count = write_pg(payload)
            total_chunks += count
            if args.dry_run:
                logger.info("[%s] %s | PG 写入 %d 块（跳过向量化）", doc_id, name, count)
                continue
            vectors = index_one(payload, embedder, collection)
            total_vectors += vectors
            with session_scope() as session:
                finish_document(session, doc_id, count, status="completed")
            logger.info("[%s] %s | 块 %d | 向量 %d", doc_id, name, count, vectors)
        except Exception as exc:
            failed += 1
            logger.error("入库失败 %s：%s", doc_id, exc)
            with session_scope() as session:
                finish_document(session, doc_id, 0, status="failed", error=str(exc)[:500])
                set_vector_status(session,
                                  [c["chunk_id"] for c in payload.get("children", [])],
                                  VECTOR_STATUS_FAILED)

    logger.info("入库完成：文档 %d 份（失败 %d），Chunk %d 个，向量 %d 条",
                len(payloads), failed, total_chunks, total_vectors)


if __name__ == "__main__":
    main()
