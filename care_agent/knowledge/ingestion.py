"""知识入库：把护理 SOP / 应急预案 / 培训材料 / 机构制度 / 活动规则
解析、切块、打标签后写入向量库。

文档格式约定（Markdown + 极简 front matter），便于运营人员直接维护：

    ---
    doc_type: 应急预案
    title: 跌倒应急预案
    applicable_scene: 夜间跌倒, 跌倒处置
    need_human: true
    ---

    正文...

运营人员不懂代码也能加文档，这是知识库能持续更新的前提。
"""

from __future__ import annotations

import os
from typing import Dict, List

from .vector_store import Chunk

DEFAULT_DOC_DIR = os.path.join(os.path.dirname(__file__), "docs")


def default_docs_path() -> str:
    return DEFAULT_DOC_DIR


def _parse_front_matter(raw: str) -> tuple[Dict[str, str], str]:
    """极简 front matter 解析，避免引入 PyYAML。"""
    if not raw.startswith("---"):
        return {}, raw
    parts = raw.split("---", 2)
    if len(parts) < 3:
        return {}, raw
    meta: Dict[str, str] = {}
    for line in parts[1].strip().splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, parts[2].strip()


def _split_paragraphs(text: str, max_len: int = 320) -> List[str]:
    """按标题/空行切段，超长再切分。段落是检索的最小语义单元。"""
    blocks: List[str] = []
    buf: List[str] = []
    for line in text.splitlines():
        if line.startswith("#") or not line.strip():
            if buf:
                blocks.append("\n".join(buf).strip())
                buf = []
            if line.startswith("#"):
                buf.append(line.lstrip("# ").strip())
        else:
            buf.append(line.strip())
    if buf:
        blocks.append("\n".join(buf).strip())

    chunks: List[str] = []
    for b in blocks:
        if not b:
            continue
        while len(b) > max_len:
            chunks.append(b[:max_len])
            b = b[max_len:]
        chunks.append(b)
    return chunks


def load_docs_from_dir(path: str) -> List[Chunk]:
    """读取目录下所有 .md，切成 Chunk 列表。"""
    if not os.path.isdir(path):
        return []
    chunks: List[Chunk] = []
    for name in sorted(os.listdir(path)):
        if not name.lower().endswith((".md", ".txt")):
            continue
        full = os.path.join(path, name)
        with open(full, encoding="utf-8") as f:
            meta, body = _parse_front_matter(f.read())
        doc_id = meta.get("doc_id") or os.path.splitext(name)[0]
        doc_type = meta.get("doc_type", "机构制度")
        title = meta.get("title", doc_id)
        scene = meta.get("applicable_scene", "")
        need_human = meta.get("need_human", "false").lower() == "true"
        for i, piece in enumerate(_split_paragraphs(body)):
            chunks.append(Chunk(
                chunk_id=f"{doc_id}-{i:03d}",
                text=piece,
                doc_id=doc_id,
                title=title,
                doc_type=doc_type,
                applicable_scene=scene,
                need_human=need_human,
            ))
    return chunks


def ingest_documents(path: str | None = None) -> int:
    """离线灌库脚本入口：python -m care_agent.knowledge.ingestion"""
    from .vector_store import knowledge_base
    n = knowledge_base.load_directory(path or DEFAULT_DOC_DIR)
    return n


if __name__ == "__main__":
    print(f"ingested {ingest_documents()} chunks")
