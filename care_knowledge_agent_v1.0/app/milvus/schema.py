"""elderly_knowledge Collection 的字段定义与创建。

设计（对应文档第四章）：
- 单 Collection 存全部静态知识，靠 org_id / knowledge_type / permission_level 等元数据过滤。
- dense_vector：BGE-M3 Dense，1024 维，COSINE。
- sparse_vector：BGE-M3 Sparse，SPARSE_FLOAT_VECTOR，IP。
- applicable_role：ARRAY[VARCHAR]，一条知识可同时适用护理员、护士等角色。
- 与 PostgreSQL 通过 chunk_id 关联，Milvus 只保存检索所需字段副本。
"""
from __future__ import annotations

from pymilvus import Collection, CollectionSchema, DataType, FieldSchema, utility

from app.config.logging import get_logger
from app.config.settings import get_settings
from app.milvus.client import ALIAS, connect

logger = get_logger(__name__)

CHUNK_ID_LEN = 100
CONTENT_LEN = 8192  # 单个 Chunk 文本上限（约 1000~1500 中文字符，留足余量）
ROLE_CAPACITY = 16


def build_fields() -> list[FieldSchema]:
    settings = get_settings()
    return [
        FieldSchema(name="chunk_id", dtype=DataType.VARCHAR, is_primary=True,
                    max_length=CHUNK_ID_LEN, description="主键，与 PostgreSQL chunk_id 对应"),
        FieldSchema(name="org_id", dtype=DataType.VARCHAR, max_length=64,
                    description="机构 ID，强制过滤字段"),
        FieldSchema(name="doc_id", dtype=DataType.VARCHAR, max_length=100,
                    description="文档 ID，用于整篇删除与版本切换"),
        FieldSchema(name="parent_id", dtype=DataType.VARCHAR, max_length=100,
                    description="父块 ID，命中 Child 后回 PostgreSQL 取父块上下文"),
        FieldSchema(name="content", dtype=DataType.VARCHAR, max_length=CONTENT_LEN,
                    description="Chunk 原文"),
        FieldSchema(name="knowledge_type", dtype=DataType.VARCHAR, max_length=50,
                    description="一级分类：nursing / policy / ..."),
        FieldSchema(name="sub_type", dtype=DataType.VARCHAR, max_length=50),
        FieldSchema(name="document_name", dtype=DataType.VARCHAR, max_length=512),
        FieldSchema(name="applicable_role", dtype=DataType.ARRAY,
                    element_type=DataType.VARCHAR, max_capacity=ROLE_CAPACITY, max_length=32,
                    description="适用角色数组"),
        FieldSchema(name="permission_level", dtype=DataType.VARCHAR, max_length=30),
        FieldSchema(name="region", dtype=DataType.VARCHAR, max_length=100),
        FieldSchema(name="effective_status", dtype=DataType.VARCHAR, max_length=30,
                    description="valid / superseded / draft / abolished"),
        FieldSchema(name="version", dtype=DataType.VARCHAR, max_length=30),
        FieldSchema(name="publish_date", dtype=DataType.VARCHAR, max_length=20),
        FieldSchema(name="page", dtype=DataType.INT64, description="来源页码"),
        FieldSchema(name="chunk_index", dtype=DataType.INT64, description="文档内分块序号"),
        FieldSchema(name="dense_vector", dtype=DataType.FLOAT_VECTOR,
                    dim=settings.EMBEDDING_DIM, description="BGE-M3 Dense 向量"),
        FieldSchema(name="sparse_vector", dtype=DataType.SPARSE_FLOAT_VECTOR,
                    description="BGE-M3 Sparse 向量"),
    ]


def create_collection(name: str | None = None, drop_if_exists: bool = False) -> Collection:
    connect()
    settings = get_settings()
    collection_name = name or settings.MILVUS_COLLECTION

    if utility.has_collection(collection_name, using=ALIAS):
        if drop_if_exists:
            logger.warning("Collection %s 已存在，按参数删除重建", collection_name)
            utility.drop_collection(collection_name, using=ALIAS)
        else:
            logger.info("Collection %s 已存在，跳过创建", collection_name)
            return Collection(collection_name, using=ALIAS)

    schema = CollectionSchema(
        fields=build_fields(),
        description="养老机构静态知识库：单 Collection + Metadata Filter",
        enable_dynamic_field=False,
    )
    collection = Collection(
        name=collection_name,
        schema=schema,
        using=ALIAS,
        consistency_level=settings.MILVUS_CONSISTENCY_LEVEL,
    )
    logger.info("Collection %s 创建完成，字段 %d 个", collection_name, len(build_fields()))
    return collection
