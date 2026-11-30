"""知识库文档管理 ORM 模型（第一阶段：静态知识库）。

表职责：
- knowledge_categories  知识分类字典（knowledge_type 的取值来源）
- knowledge_documents   文档主表，管理文档生命周期与版本、时效
- knowledge_chunks      Chunk 原文与元数据，作为溯源与重建向量的依据

与 Milvus 的关系：两边通过 chunk_id 关联，Milvus 只保存检索所需字段副本。
"""
from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from app.database.postgres import Base

# 文档处理状态：入库状态机，禁止"先写 PG 再假设 Milvus 成功"
DOC_STATUS = ("pending", "processing", "completed", "failed", "deleted")
# 知识时效状态
EFFECTIVE_STATUS = ("valid", "superseded", "draft", "abolished")
# Chunk 向量同步状态：na 表示 Parent 只存原文、不需要向量
VECTOR_STATUS = ("pending", "synced", "failed", "na")


def _ts() -> DateTime:
    return DateTime(timezone=True)


class KnowledgeCategory(Base):
    """知识分类字典表。"""

    __tablename__ = "knowledge_categories"

    id = Column(BigInteger, primary_key=True)
    category_code = Column(String(50), unique=True, nullable=False, comment="分类编码，如 nursing")
    category_name = Column(String(100), nullable=False, comment="分类名称，如 护理知识")
    parent_id = Column(BigInteger, nullable=True, comment="父分类 ID，一级分类为空")
    description = Column(Text, nullable=True)


class KnowledgeDocument(Base):
    """知识文档主表：机构隔离 + 分类 + 权限 + 版本 + 时效 + 入库状态。"""

    __tablename__ = "knowledge_documents"

    id = Column(BigInteger, primary_key=True)

    org_id = Column(String(64), nullable=False, comment="机构 ID，来自认证上下文，不可由前端传入")
    doc_id = Column(String(100), unique=True, nullable=False, comment="文档唯一 ID")

    document_name = Column(String(255), nullable=False)
    file_path = Column(Text, nullable=False)
    file_type = Column(String(30), nullable=True, comment="pdf / docx / txt / md")

    knowledge_type = Column(String(50), nullable=False, comment="一级分类编码，Milvus 过滤字段")
    sub_type = Column(String(50), nullable=True, comment="二级分类，如 basic_care")

    applicable_role = Column(JSONB, nullable=False, server_default=text("'[]'::jsonb"), comment="适用角色数组")
    permission_level = Column(String(30), nullable=False, server_default=text("'staff'"), comment="public/staff/nurse/admin")

    region = Column(String(100), nullable=True)

    publish_date = Column(Date, nullable=True)
    effective_from = Column(Date, nullable=True)
    effective_to = Column(Date, nullable=True)
    effective_status = Column(String(30), nullable=False, server_default=text("'valid'"))

    version = Column(String(30), nullable=True)
    file_hash = Column(String(128), nullable=True, comment="文件 Hash，用于去重与版本识别")

    status = Column(String(30), nullable=False, server_default=text("'pending'"))
    chunk_count = Column(Integer, nullable=False, server_default=text("0"))
    error_message = Column(Text, nullable=True)

    created_at = Column(_ts(), nullable=False, server_default=text("CURRENT_TIMESTAMP"))
    updated_at = Column(_ts(), nullable=False, server_default=text("CURRENT_TIMESTAMP"),
                        onupdate=text("CURRENT_TIMESTAMP"))

    __table_args__ = (
        CheckConstraint(
            "status in ('pending','processing','completed','failed','deleted')",
            name="ck_knowledge_doc_status",
        ),
        CheckConstraint(
            "effective_status in ('valid','superseded','draft','abolished')",
            name="ck_knowledge_doc_effective_status",
        ),
        Index("idx_knowledge_doc_type", "org_id", "knowledge_type"),
        Index("idx_knowledge_doc_status", "org_id", "effective_status"),
        Index("idx_knowledge_doc_hash", "org_id", "file_hash"),  # 文件去重
    )


class KnowledgeChunk(Base):
    """Chunk 表：保存原文与完整元数据，用于溯源、重建向量、更新与删除。"""

    __tablename__ = "knowledge_chunks"

    id = Column(BigInteger, primary_key=True)

    org_id = Column(String(64), nullable=False)
    doc_id = Column(String(100), nullable=False, comment="关联 knowledge_documents.doc_id")
    chunk_id = Column(String(100), unique=True, nullable=False, comment="Milvus 主键，与向量库一一对应")
    chunk_index = Column(Integer, nullable=False)

    content = Column(Text, nullable=False)
    metadata_ = Column("metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb"))

    token_count = Column(Integer, nullable=True)
    vector_status = Column(String(30), nullable=False, server_default=text("'pending'"))

    created_at = Column(_ts(), nullable=False, server_default=text("CURRENT_TIMESTAMP"))

    __table_args__ = (
        CheckConstraint(
            "vector_status in ('pending','synced','failed','na')",
            name="ck_knowledge_chunk_vector_status",
        ),
        UniqueConstraint("doc_id", "chunk_index", name="uq_knowledge_chunk_doc_index"),
        Index("idx_knowledge_chunks_doc", "doc_id"),
        Index("idx_knowledge_chunks_org_doc", "org_id", "doc_id"),
        Index("idx_knowledge_chunks_vector_status", "org_id", "vector_status"),
    )
