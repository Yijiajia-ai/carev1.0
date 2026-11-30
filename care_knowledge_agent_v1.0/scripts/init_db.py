"""初始化知识库相关表：建表 + 灌入知识分类字典。

用法：
    python scripts/init_db.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import inspect, select, text

from app.config.logging import get_logger, setup_logging
from app.database.models import KnowledgeCategory
from app.database.postgres import Base, get_engine, session_scope

logger = get_logger(__name__)

# (分类编码, 分类名称, 说明) —— 与文档 3.1 知识库分类设计一致
DEFAULT_CATEGORIES = [
    ("nursing", "护理知识", "基础护理、生活照料、失能护理"),
    ("institution", "机构制度", "员工管理、护理制度、入住制度"),
    ("policy", "政策法规", "国家政策、地方政策、行业标准"),
    ("health", "健康知识", "高血压、糖尿病、慢性病"),
    ("medication", "用药知识", "用药规范、药品安全"),
    ("nutrition", "膳食营养", "营养搭配、特殊膳食"),
    ("psychology", "心理支持", "老年心理、情绪疏导"),
    ("emergency", "应急预案", "跌倒、走失、噎食、消防"),
    ("rehabilitation", "康复训练", "肢体康复、认知训练"),
    ("equipment", "设施设备", "轮椅、护理床、呼叫器"),
]


def create_tables() -> None:
    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    tables = sorted(inspect(engine).get_table_names())
    logger.info("已存在的表: %s", ", ".join(tables))


def migrate_vector_status() -> None:
    """Parent 块只存原文、不向量化，需要 na 状态；老表的检查约束只有 3 个取值。"""
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text(
            "ALTER TABLE knowledge_chunks "
            "DROP CONSTRAINT IF EXISTS ck_knowledge_chunk_vector_status"))
        conn.execute(text(
            "ALTER TABLE knowledge_chunks "
            "ADD CONSTRAINT ck_knowledge_chunk_vector_status "
            "CHECK (vector_status in ('pending','synced','failed','na'))"))
    logger.info("knowledge_chunks.vector_status 约束已更新（新增 na）")


def seed_categories() -> int:
    added = 0
    with session_scope() as session:
        existing = set(session.scalars(select(KnowledgeCategory.category_code)).all())
        for code, name, desc in DEFAULT_CATEGORIES:
            if code in existing:
                continue
            session.add(KnowledgeCategory(category_code=code, category_name=name, description=desc))
            added += 1
    logger.info("知识分类字典: 新增 %d 条，已存在 %d 条", added, len(DEFAULT_CATEGORIES) - added)
    return added


def main() -> None:
    setup_logging()
    create_tables()
    migrate_vector_status()
    seed_categories()
    logger.info("数据库初始化完成")


if __name__ == "__main__":
    main()
