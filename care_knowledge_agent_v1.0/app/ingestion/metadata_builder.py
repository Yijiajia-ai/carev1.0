"""Chunk 元数据构建。

PostgreSQL 的 knowledge_chunks.metadata 与 Milvus 的过滤字段都出自这里，因此：
1. Child 必须完整继承 org_id / doc_id / knowledge_type / applicable_role /
   permission_level / version / effective_status，检索阶段才能做机构与权限过滤。
2. 政策类额外保留 chapter、article，便于按"第几章第几条"溯源。
3. page_no 来自解析阶段的页码归属，不靠 Chunk 顺序推断。
"""
from __future__ import annotations

import re

_ARTICLE_RE = re.compile(r"第[一二三四五六七八九十百千零〇0-9]+条")
_CHAPTER_RE = re.compile(r"第[一二三四五六七八九十百千零〇0-9]+[章篇]")
_SECTION_RE = re.compile(r"第[一二三四五六七八九十百千]+[节]|第[一二三四五六七八九十百千]+[章篇]")


def build_document_metadata(manifest_entry: dict, parse_meta: dict | None = None) -> dict:
    """合并清单元数据与解析元数据，得到文档级元数据。"""
    parse_meta = parse_meta or {}
    return {
        "org_id": manifest_entry.get("org_id", "org_001"),
        "doc_id": manifest_entry.get("doc_id") or parse_meta.get("doc_id", ""),
        "document_name": manifest_entry.get("document_name")
        or parse_meta.get("document_name", ""),
        "knowledge_type": manifest_entry.get("knowledge_type")
        or parse_meta.get("knowledge_type", ""),
        "sub_type": manifest_entry.get("sub_type") or parse_meta.get("sub_type"),
        "document_type": manifest_entry.get("document_type"),
        "applicable_role": manifest_entry.get("applicable_role", []),
        "permission_level": manifest_entry.get("permission_level", "staff"),
        "region": manifest_entry.get("region"),
        "publish_date": manifest_entry.get("publish_date"),
        "version": manifest_entry.get("version"),
        "effective_status": manifest_entry.get("effective_status", "valid"),
        "source_file": manifest_entry.get("file_path") or parse_meta.get("source_file"),
        "parser": parse_meta.get("parser"),
        "page_count": parse_meta.get("page_count"),
    }


def _first_match(headings: dict, pattern: re.Pattern) -> str | None:
    for value in headings.values():
        if value and pattern.search(value):
            return value
    return None


def heading_path(headings: dict) -> str:
    """把标题层级拼成 一级 > 二级 > 三级，供溯源展示。"""
    return " > ".join(v for v in headings.values() if v)


def build_chunk_metadata(doc_meta: dict, *, chunk_id: str, parent_id: str | None,
                         chunk_index: int, chunk_level: str, headings: dict,
                         page_no: int | None, char_count: int) -> dict:
    """生成 Chunk 元数据：文档级字段 + 结构字段 + 位置字段。"""
    chapter = _first_match(headings, _CHAPTER_RE)
    article = _first_match(headings, _ARTICLE_RE)
    section = _first_match(headings, _SECTION_RE)
    if section is None:
        # 没有章/节时，用最深的标题作为小节名
        values = [v for v in headings.values() if v]
        section = values[-1] if values else None

    return {
        # —— 过滤与隔离字段（Milvus 检索时要用到）——
        "org_id": doc_meta.get("org_id"),
        "doc_id": doc_meta.get("doc_id"),
        "knowledge_type": doc_meta.get("knowledge_type"),
        "sub_type": doc_meta.get("sub_type"),
        "document_type": doc_meta.get("document_type"),
        "applicable_role": doc_meta.get("applicable_role", []),
        "permission_level": doc_meta.get("permission_level"),
        "region": doc_meta.get("region"),
        "effective_status": doc_meta.get("effective_status"),
        "version": doc_meta.get("version"),
        "publish_date": doc_meta.get("publish_date"),
        # —— 溯源字段 ——
        "document_name": doc_meta.get("document_name"),
        "chunk_id": chunk_id,
        "parent_id": parent_id,
        "chunk_index": chunk_index,
        "chunk_level": chunk_level,  # parent / child
        "section_path": heading_path(headings),
        "chapter": chapter,
        "section": section,
        "article": article,
        "page_no": page_no,
        "char_count": char_count,
    }
