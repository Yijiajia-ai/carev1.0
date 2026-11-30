"""知识与数据层入口：向量知识库 + 文档入库。"""

from .ingestion import DEFAULT_DOC_DIR, ingest_documents, load_docs_from_dir
from .vector_store import (
    Chunk,
    Embedder,
    MemoryVectorStore,
    VectorKnowledgeBase,
    knowledge_base,
)

__all__ = [
    "Chunk", "Embedder", "MemoryVectorStore", "VectorKnowledgeBase",
    "knowledge_base", "ingest_documents", "load_docs_from_dir", "DEFAULT_DOC_DIR",
]
