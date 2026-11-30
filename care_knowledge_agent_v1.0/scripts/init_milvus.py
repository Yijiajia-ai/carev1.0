"""初始化 Milvus：创建 elderly_knowledge 集合与索引。

用法：
    python scripts/init_milvus.py                 # 创建/复用集合并建索引
    python scripts/init_milvus.py --recreate      # 删除后重建（会清空已有向量）
    python scripts/init_milvus.py --smoke         # 额外做一次插入/检索/删除冒烟测试
"""
from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pymilvus import Collection, utility  # noqa: E402

from app.config.logging import get_logger, setup_logging  # noqa: E402
from app.config.settings import get_settings  # noqa: E402
from app.milvus.client import ALIAS, connect  # noqa: E402
from app.milvus.index import create_indexes, load_collection  # noqa: E402
from app.milvus.schema import create_collection  # noqa: E402

logger = get_logger(__name__)
SMOKE_CHUNK_ID = "__smoke_test__"


def describe(collection: Collection) -> None:
    logger.info("集合：%s（实体数 %d）", collection.name, collection.num_entities)
    for field in collection.schema.fields:
        extra = ""
        if field.dtype.name == "FLOAT_VECTOR":
            extra = f", dim={field.params.get('dim')}"
        if field.dtype.name == "ARRAY":
            extra = f", capacity={field.params.get('max_capacity')}"
        logger.info("  - %-18s %-20s%s", field.name, field.dtype.name, extra)
    for idx in collection.indexes:
        logger.info("  索引 %-18s %s", idx.field_name, idx.params.get("index_type"))


def smoke_test(collection: Collection, dim: int) -> None:
    """插入一条假数据 → 检索 → 删除，验证字段与索引可用。"""
    rng = random.Random(0)
    vector = [rng.uniform(-1, 1) for _ in range(dim)]
    row = {
        "chunk_id": SMOKE_CHUNK_ID,
        "org_id": "org_001",
        "doc_id": "__smoke__",
        "parent_id": "__smoke_parent__",
        "content": "冒烟测试用数据，验证字段定义与混合检索可用。",
        "knowledge_type": "nursing",
        "sub_type": "smoke",
        "document_name": "smoke_test",
        "applicable_role": ["caregiver", "nurse"],
        "permission_level": "staff",
        "region": "全国",
        "effective_status": "valid",
        "version": "1.0",
        "publish_date": "2025-01-01",
        "page": 1,
        "chunk_index": 0,
        "dense_vector": vector,
        "sparse_vector": {1: 1.0, 7: 0.5},
    }
    collection.insert([row])
    collection.flush()
    logger.info("冒烟：已插入 1 条，实体数 %d", collection.num_entities)

    results = collection.search(
        data=[vector],
        anns_field="dense_vector",
        param={"metric_type": "COSINE", "params": {"ef": 16}},
        limit=3,
        expr='org_id == "org_001" and permission_level == "staff"',
        output_fields=["chunk_id", "knowledge_type", "applicable_role"],
    )
    hits = [(h.id, round(h.distance, 4)) for h in results[0]]
    logger.info("冒烟：Dense 检索命中 %s", hits)
    if not hits:
        raise RuntimeError("冒烟检索无结果，请检查索引与 load 状态")

    collection.delete(expr=f'chunk_id == "{SMOKE_CHUNK_ID}"')
    collection.flush()
    logger.info("冒烟：已清理，实体数 %d", collection.num_entities)


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="初始化 Milvus 集合与索引")
    parser.add_argument("--recreate", action="store_true", help="删除并重建集合")
    parser.add_argument("--smoke", action="store_true", help="执行插入/检索/删除冒烟测试")
    args = parser.parse_args()

    settings = get_settings()
    connect()
    collection = create_collection(drop_if_exists=args.recreate)
    create_indexes(collection)
    load_collection(collection)
    describe(collection)

    if args.smoke:
        smoke_test(collection, settings.EMBEDDING_DIM)

    logger.info("当前集合列表：%s", utility.list_collections(using=ALIAS))
    logger.info("Milvus 初始化完成")


if __name__ == "__main__":
    main()
