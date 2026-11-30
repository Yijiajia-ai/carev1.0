"""elderly_knowledge 的索引管理。

- dense_vector：HNSW / COSINE，M=16、efConstruction=200
- sparse_vector：SPARSE_INVERTED_INDEX / IP，DAAT_MAXSCORE
- 过滤字段：INVERTED 索引，加速 org_id / doc_id / knowledge_type / effective_status 过滤
"""
from __future__ import annotations

from pymilvus import Collection, utility

from app.config.logging import get_logger
from app.milvus.client import ALIAS

logger = get_logger(__name__)

DENSE_INDEX = {
    "field_name": "dense_vector",
    "index_type": "HNSW",
    "metric_type": "COSINE",
    "params": {"M": 16, "efConstruction": 200},
}
SPARSE_INDEX = {
    "field_name": "sparse_vector",
    "index_type": "SPARSE_INVERTED_INDEX",
    "metric_type": "IP",
    "params": {"inverted_index_algo": "DAAT_MAXSCORE"},
}
# 高频过滤字段，建 INVERTED 索引
SCALAR_INDEX_FIELDS = ["org_id", "doc_id", "knowledge_type", "effective_status"]


def create_indexes(collection: Collection) -> None:
    existing = {idx.field_name for idx in collection.indexes}
    targets = [DENSE_INDEX, SPARSE_INDEX] + [
        {"field_name": f, "index_type": "INVERTED"} for f in SCALAR_INDEX_FIELDS
    ]
    for spec in targets:
        field = spec["field_name"]
        if field in existing:
            logger.info("字段 %s 索引已存在，跳过", field)
            continue
        # pymilvus 签名为 create_index(field_name, index_params)，关键字名是 index_params
        params = {k: v for k, v in spec.items() if k != "field_name"}
        collection.create_index(field_name=field, index_params=params)
        logger.info("字段 %s 索引创建完成：%s", field, params.get("index_type"))


def _is_loaded(collection: Collection) -> bool:
    state = utility.load_state(collection.name, using=ALIAS)
    return str(state).endswith("Loaded")


def load_collection(collection: Collection) -> None:
    """检索前必须 load；已加载则跳过。"""
    if _is_loaded(collection):
        logger.info("Collection %s 已在内存中", collection.name)
        return
    collection.load()
    logger.info("Collection %s 已加载到内存", collection.name)


def build_progress(collection: Collection) -> dict:
    return utility.index_building_progress(collection.name, using=ALIAS)
