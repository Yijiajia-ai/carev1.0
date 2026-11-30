"""Milvus 连接与 Collection 获取（惰性连接）。"""
from __future__ import annotations

from functools import lru_cache

from pymilvus import Collection, connections, utility

from app.config.logging import get_logger
from app.config.settings import get_settings

logger = get_logger(__name__)
ALIAS = "default"


@lru_cache
def connect() -> None:
    """建立 Milvus 连接（幂等，重复调用不会重复连接）。"""
    settings = get_settings()
    if not connections.has_connection(ALIAS):
        connections.connect(
            alias=ALIAS,
            host=settings.MILVUS_HOST,
            port=str(settings.MILVUS_PORT),
        )
    logger.info("Milvus 已连接 %s:%s", settings.MILVUS_HOST, settings.MILVUS_PORT)


def has_collection(name: str | None = None) -> bool:
    connect()
    return utility.has_collection(name or get_settings().MILVUS_COLLECTION, using=ALIAS)


def get_collection(name: str | None = None) -> Collection:
    """获取已存在的 Collection，不存在则抛错（建库请用 schema.create_collection）。"""
    connect()
    collection_name = name or get_settings().MILVUS_COLLECTION
    if not utility.has_collection(collection_name, using=ALIAS):
        raise RuntimeError(
            f"Collection {collection_name} 不存在，请先执行 python scripts/init_milvus.py"
        )
    return Collection(collection_name, using=ALIAS)


def disconnect() -> None:
    if connections.has_connection(ALIAS):
        connections.disconnect(ALIAS)
